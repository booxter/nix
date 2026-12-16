"use strict";

const {
  readReport,
  renderComments,
  commentMarker,
} = require("./config-diff-report.cjs");

const normalizeLogin = (login) => login?.replace(/\[bot\]$/, "");

async function previousReports(github, pr) {
  const previous = [];
  let cursor = null;
  do {
    const { viewer, repository } = await github.graphql(
      `
        query($owner: String!, $repo: String!, $pull_number: Int!, $cursor: String) {
          viewer { login }
          repository(owner: $owner, name: $repo) {
            pullRequest(number: $pull_number) {
              comments(first: 100, after: $cursor) {
                nodes { id body isMinimized author { login } }
                pageInfo { hasNextPage endCursor }
              }
            }
          }
        }
      `,
      { ...pr, cursor },
    );

    const bot = normalizeLogin(viewer.login);
    const { nodes, pageInfo } = repository.pullRequest.comments;
    for (const comment of nodes) {
      if (
        !comment.isMinimized &&
        normalizeLogin(comment.author?.login) === bot &&
        comment.body.startsWith(commentMarker)
      ) {
        previous.push(comment.id);
      }
    }
    cursor = pageInfo.hasNextPage ? pageInfo.endCursor : null;
  } while (cursor);
  return previous;
}

async function publishComments(github, core, pr, bodies) {
  // Snapshot the old IDs first. Keep the last complete report visible if any part fails.
  let previous = [];
  try {
    previous = await previousReports(github, pr);
  } catch (error) {
    core.warning(`Could not inspect previous config diffs: ${error.message}`);
  }

  for (const body of bodies) {
    await github.rest.issues.createComment({
      owner: pr.owner,
      repo: pr.repo,
      issue_number: pr.pull_number,
      body,
    });
  }

  for (const subjectId of previous) {
    try {
      await github.graphql(
        `
          mutation($subjectId: ID!) {
            minimizeComment(input: {subjectId: $subjectId, classifier: OUTDATED}) {
              minimizedComment { isMinimized }
            }
          }
        `,
        { subjectId },
      );
    } catch (error) {
      core.warning(
        `Could not minimize config diff ${subjectId}: ${error.message}`,
      );
    }
  }
}

function autoMergeSkipReason(pull, report, files) {
  if (!report.hasTargets) {
    return "no config diff targets";
  }
  if (report.major.length) {
    return "major changes or failed diffs";
  }
  if (pull.draft || pull.state !== "open") {
    return "draft or closed pull request";
  }
  if (
    pull.head.ref !== "ci/flake-update" ||
    pull.title !== "flake: update inputs" ||
    !pull.body?.includes("Automated update of flake inputs.") ||
    !pull.body?.includes("Trigger: schedule")
  ) {
    return "not a scheduled flake input update";
  }
  if (files.length !== 1 || files[0].filename !== ".tack/pins.lock.json") {
    return "the update is not lock-only";
  }
  return null;
}

async function enableAutoMerge(github, core, pr, pull, report) {
  try {
    // Only single-file PRs need a lookup. Request two to detect a newly added file.
    const files =
      pull.changed_files === 1
        ? (await github.rest.pulls.listFiles({ ...pr, per_page: 2 })).data
        : [];
    const reason = autoMergeSkipReason(pull, report, files);
    if (reason) {
      core.notice(`Skipping auto-merge: ${reason}.`);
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
    core.notice("Enabled auto-merge for the scheduled lock update.");
  } catch (error) {
    core.warning(`Could not enable auto-merge: ${error.message}`);
  }
}

async function postConfigDiffs({
  github,
  context,
  core,
  env = process.env,
  diffDir = env.DIFF_DIR,
}) {
  const run = context.payload.workflow_run;
  if (run.pull_requests.length !== 1) {
    core.warning("No unique PR for this CI run.");
    return;
  }
  const pr = { ...context.repo, pull_number: run.pull_requests[0].number };
  const { data: pull } = await github.rest.pulls.get(pr);
  if (pull.head.sha !== run.head_sha) {
    core.notice(`Skipping config diff for stale PR head ${run.head_sha}.`);
    return;
  }

  let report;
  try {
    report = readReport(diffDir, env.BUILD_MATRIX);
  } catch (error) {
    core.warning(`Skipping config diff report: ${error.message}`);
    return;
  }

  const bodies = renderComments(report, {
    BASE_SHA: pull.base.sha,
    HEAD_SHA: pull.merge_commit_sha,
    PR_HEAD_SHA: run.head_sha,
    RUN_URL: run.html_url,
  });
  await publishComments(github, core, pr, bodies);
  await enableAutoMerge(github, core, pr, pull, report);
}

module.exports = { postConfigDiffs, autoMergeSkipReason };
