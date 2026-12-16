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

// Numeric GitHub identity of booxter-nix-updates[bot], independent of display names.
const updateBotId = 361324065;

function autoMergeSkipReason(pull, files) {
  if (pull.user.id !== updateBotId || pull.user.type !== "Bot") {
    return "unexpected PR author";
  }
  if (pull.base.ref !== "master" || pull.head.repo?.id !== pull.base.repo.id) {
    return "unexpected base branch or fork";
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

async function enableAutoMerge({ github, context, core, env = process.env }) {
  const pr = { ...context.repo, pull_number: Number(env.PR_NUMBER) };
  const expectedHeadOid = context.payload.workflow_run.head_sha;
  try {
    // A second file disqualifies the PR regardless of any later pages.
    const { data: files } = await github.rest.pulls.listFiles({
      ...pr,
      per_page: 2,
    });
    const { data: pull } = await github.rest.pulls.get(pr);
    if (
      pull.head.sha !== expectedHeadOid ||
      pull.merge_commit_sha !== env.TESTED_MERGE
    ) {
      core.notice("Skipping auto-merge because the tested revision changed.");
      return;
    }

    const reason = autoMergeSkipReason(pull, files);
    if (reason) {
      core.notice(`Skipping auto-merge: ${reason}.`);
      return;
    }

    await github.graphql(
      `
        mutation($pullRequestId: ID!, $expectedHeadOid: GitObjectID!) {
          enablePullRequestAutoMerge(input: {
            pullRequestId: $pullRequestId
            expectedHeadOid: $expectedHeadOid
          }) {
            pullRequest { number }
          }
        }
      `,
      { pullRequestId: pull.node_id, expectedHeadOid },
    );
    core.notice("Enabled auto-merge for the scheduled lock update.");
  } catch (error) {
    core.warning(`Could not enable auto-merge: ${error.message}`);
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
  const { data } = await github.rest.pulls.list({
    ...repo,
    state: "open",
    head: `${run.head_repository.owner.login}:${run.head_branch}`,
  });
  const matches = data.filter((pull) => pull.head.sha === run.head_sha);
  if (matches.length === 1) {
    return matches[0].number;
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
  const number = await associatedPull(github, context.repo, run);
  if (!number) {
    core.warning("No unique PR for this CI run.");
    return;
  }
  const pr = { ...context.repo, pull_number: number };
  const { data: pull } = await github.rest.pulls.get(pr);
  if (
    pull.state !== "open" ||
    !pull.merge_commit_sha ||
    pull.head.sha !== run.head_sha ||
    !run.head_repository ||
    pull.head.repo?.id !== run.head_repository.id ||
    pull.head.ref !== run.head_branch
  ) {
    core.notice(`Skipping config diff for stale PR head ${run.head_sha}.`);
    return;
  }

  let report;
  try {
    report = readReport(diffDir, env.DIFF_TARGETS, pull);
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
    BASE_SHA: pull.base.sha,
    HEAD_SHA: pull.merge_commit_sha,
    PR_HEAD_SHA: run.head_sha,
    RUN_URL: run.html_url,
  });
  await publishComments(github, core, pr, bodies);
  if (report.hasTargets && !report.major.length && !report.problems.length) {
    core.setOutput("candidate", number);
    core.setOutput("merge", pull.merge_commit_sha);
  }
}

module.exports = { postConfigDiffs, enableAutoMerge, autoMergeSkipReason };
