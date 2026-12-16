"use strict";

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
    !pull.body?.startsWith("<!-- scheduled-flake-update -->\n")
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

module.exports = { autoMergeSkipReason, enableAutoMerge };
