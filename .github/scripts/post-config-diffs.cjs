"use strict";

const {
  readReport,
  renderComments,
  commentMarker,
} = require("./config-diff-report.cjs");

const normalizeLogin = (login) => (login || "").replace(/\[bot\]$/, "");

async function fetchBotLogin(github, core) {
  try {
    const result = await github.graphql(`
      query {
        viewer {
          login
        }
      }
    `);
    return result.viewer.login;
  } catch (error) {
    core.warning(`Could not resolve authenticated bot user: ${error.message}`);
    return "github-actions[bot]";
  }
}

async function fetchPullRequestComments(github, pr) {
  const comments = [];
  let cursor = null;
  let hasNextPage = true;

  while (hasNextPage) {
    const result = await github.graphql(
      `
        query($owner: String!, $repo: String!, $number: Int!, $cursor: String) {
          repository(owner: $owner, name: $repo) {
            pullRequest(number: $number) {
              comments(first: 100, after: $cursor) {
                nodes {
                  id
                  body
                  isMinimized
                  url
                  author {
                    login
                  }
                }
                pageInfo {
                  hasNextPage
                  endCursor
                }
              }
            }
          }
        }
      `,
      {
        ...pr,
        cursor,
      },
    );

    const connection = result.repository.pullRequest.comments;
    comments.push(...connection.nodes);
    hasNextPage = connection.pageInfo.hasNextPage;
    cursor = connection.pageInfo.endCursor;
  }

  return comments;
}

async function minimizePreviousComments(github, core, pr) {
  let previousComments = [];
  try {
    const botLogin = await fetchBotLogin(github, core);
    const comments = await fetchPullRequestComments(github, pr);
    previousComments = comments.filter(
      (comment) =>
        !comment.isMinimized &&
        normalizeLogin(comment.author?.login) === normalizeLogin(botLogin) &&
        comment.body?.startsWith(commentMarker),
    );
  } catch (error) {
    core.warning(
      `Could not inspect previous config diff comments: ${error.message}`,
    );
    return;
  }

  if (previousComments.length === 0) {
    return;
  }

  core.notice(
    `Marking ${previousComments.length} previous config diff comment(s) as outdated.`,
  );
  for (const comment of previousComments) {
    try {
      await github.graphql(
        `
          mutation($subjectId: ID!) {
            minimizeComment(input: {subjectId: $subjectId, classifier: OUTDATED}) {
              minimizedComment {
                isMinimized
              }
            }
          }
        `,
        { subjectId: comment.id },
      );
    } catch (error) {
      core.warning(
        `Could not mark previous config diff comment ${comment.url} as outdated: ${error.message}`,
      );
    }
  }
}

async function isScheduledLockUpdate(github, pr, pull) {
  const body = pull.body || "";
  if (
    pull.head.ref !== "ci/flake-update" ||
    pull.title !== "flake: update inputs" ||
    !body.includes("Automated update of flake inputs.") ||
    !body.includes("Trigger: schedule")
  ) {
    return false;
  }

  const files = await github.paginate(github.rest.pulls.listFiles, {
    owner: pr.owner,
    repo: pr.repo,
    pull_number: pr.number,
    per_page: 100,
  });
  return files.length === 1 && files[0].filename === ".tack/pins.lock.json";
}

async function enableAutoMerge(github, core, pr, pull, report) {
  if (report.major.length || !report.hasTargets) {
    core.notice(
      report.major.length
        ? "Skipping auto-merge because major config diff changes were detected."
        : "Skipping auto-merge because the matrix has no config diff-capable targets.",
    );
    return;
  }

  if (pull.draft) {
    core.notice("Skipping auto-merge because the pull request is a draft.");
    return;
  }

  if (pull.state !== "open") {
    core.notice(
      `Skipping auto-merge because the pull request is ${pull.state}.`,
    );
    return;
  }

  try {
    if (!(await isScheduledLockUpdate(github, pr, pull))) {
      core.notice(
        "Skipping auto-merge because this is not a scheduled flake input update PR.",
      );
      return;
    }

    await github.graphql(
      `
        mutation($pullRequestId: ID!) {
          enablePullRequestAutoMerge(input: {pullRequestId: $pullRequestId}) {
            pullRequest { number }
          }
        }
      `,
      { pullRequestId: pull.node_id },
    );
    core.notice(
      "Enabled auto-merge because no major config diff changes were detected.",
    );
  } catch (error) {
    core.warning(`Could not enable auto-merge: ${error.message}`);
  }
}

module.exports = async function postConfigDiffs({
  github,
  context,
  core,
  env = process.env,
  diffDir = "diff-output",
}) {
  const pr = { ...context.repo, number: context.payload.pull_request.number };
  const { data: pull } = await github.rest.pulls.get({
    ...context.repo,
    pull_number: pr.number,
  });
  if (pull.head.sha !== env.PR_HEAD_SHA) {
    core.notice(
      `Skipping config diff comment for stale PR head ${env.PR_HEAD_SHA}; current head is ${pull.head.sha}.`,
    );
    return;
  }

  let report;
  try {
    report = readReport(diffDir, env.BUILD_MATRIX);
  } catch (error) {
    core.warning(`Skipping config diff report: ${error.message}`);
    return;
  }

  const bodies = renderComments(report, env);
  await minimizePreviousComments(github, core, pr);
  for (const body of bodies) {
    await github.rest.issues.createComment({
      ...context.repo,
      issue_number: pr.number,
      body,
    });
  }

  await enableAutoMerge(github, core, pr, pull, report);
};
