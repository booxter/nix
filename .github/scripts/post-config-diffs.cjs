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

async function publishComments(github, core, pr, bodies, replacePrevious) {
  // Snapshot the old IDs first. Keep the last complete report visible if any part fails.
  let previous = [];
  try {
    if (replacePrevious) {
      previous = await previousReports(github, pr);
    }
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

async function associatedPull(github, repo, run) {
  if (run.pull_requests.length === 1) {
    return run.pull_requests[0].number;
  }
  // Fork runs can have an empty pull_requests list. Use GitHub's PR records,
  // never a PR number from downloaded data.
  if (run.pull_requests.length || !run.head_repository) {
    return;
  }
  // Commit lookup omits PRs closed without merging. Check all branch heads first.
  const branches = await github.paginate(github.rest.pulls.list, {
    ...repo,
    state: "all",
    head: `${run.head_repository.owner.login}:${run.head_branch}`,
    per_page: 100,
  });
  const exact = branches.filter((pull) => pull.head.sha === run.head_sha);
  if (exact.length) {
    return exact.length === 1 ? exact[0].number : undefined;
  }

  // The branch may have advanced since the run started.
  const pulls = await github.paginate(
    github.rest.repos.listPullRequestsAssociatedWithCommit,
    { ...repo, commit_sha: run.head_sha, per_page: 100 },
  );
  const matches = pulls.filter(
    (pull) =>
      pull.head.repo?.id === run.head_repository.id &&
      pull.head.ref === run.head_branch,
  );
  if (matches.length === 1) {
    return matches[0].number;
  }
}

// A failed upload can leave the previous attempt's artifact in place.
// Only jobs that actually ran again need a fresh comparison.
async function buildAttempts(github, repo, run) {
  if (run.run_attempt === 1) {
    return () => 1;
  }
  const jobs = await github.paginate(
    github.rest.actions.listJobsForWorkflowRun,
    {
      ...repo,
      run_id: run.id,
      filter: "all",
      per_page: 100,
    },
  );
  const latest = new Map();
  for (const job of jobs) {
    latest.set(job.name, Math.max(latest.get(job.name) ?? 0, job.run_attempt));
  }
  return (name) => latest.get(name);
}

async function postConfigDiffs({
  github,
  context,
  core,
  env = process.env,
  diffDir = env.DIFF_DIR,
}) {
  const run = context.payload.workflow_run;
  const number = await associatedPull(github, context.repo, run);
  if (!number) {
    core.warning("No unique PR for this CI run.");
    return;
  }
  const pr = { ...context.repo, pull_number: number };
  const { data: pull } = await github.rest.pulls.get(pr);
  if (
    !run.head_repository ||
    pull.head.repo?.id !== run.head_repository.id ||
    pull.head.ref !== run.head_branch
  ) {
    core.warning("CI run does not match the PR repository and branch.");
    return;
  }

  let report;
  try {
    const attempt = await buildAttempts(github, context.repo, run);
    report = readReport(diffDir, env.DIFF_TARGETS, run.head_sha, attempt);
  } catch (error) {
    core.warning(`Skipping config diff report: ${error.message}`);
    return;
  }

  if (report.problems.length) {
    core.warning(report.problems.join("\n"));
    if (
      !report.major.length &&
      !report.minor.length &&
      !report.unchanged.length
    ) {
      return;
    }
  }
  const bodies = renderComments(report, {
    BASE_SHA: report.base,
    HEAD_SHA: report.merge,
    PR_HEAD_SHA: run.head_sha,
    RUN_URL: run.html_url,
  });
  // Only a complete comparison of the current revisions can replace prior reports.
  const canReplace =
    !report.problems.length &&
    pull.head.sha === run.head_sha &&
    pull.base.sha === report.base &&
    pull.merge_commit_sha === report.merge;
  await publishComments(github, core, pr, bodies, canReplace);

  if (
    canReplace &&
    pull.state === "open" &&
    run.conclusion === "success" &&
    !report.major.length
  ) {
    core.setOutput("candidate", number);
    core.setOutput("merge", pull.merge_commit_sha);
  }
}

module.exports = { postConfigDiffs };
