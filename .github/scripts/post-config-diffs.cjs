"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { stripVTControlCharacters } = require("node:util");

module.exports = async function postConfigDiffs({
  github,
  context,
  core,
  env = process.env,
  diffDir = "diff-output",
}) {
  const { owner, repo } = context.repo;

  const pull = await github.rest.pulls.get({
    owner,
    repo,
    pull_number: context.payload.pull_request.number,
  });
  const currentPrHeadSha = pull.data.head.sha;
  const runPrHeadSha = env.PR_HEAD_SHA;
  if (currentPrHeadSha !== runPrHeadSha) {
    core.notice(
      `Skipping config diff comment for stale PR head ${runPrHeadSha}; current head is ${currentPrHeadSha}.`,
    );
    return;
  }

  let buildMatrix = { include: [] };
  try {
    buildMatrix = JSON.parse(env.BUILD_MATRIX || "{\"include\":[]}");
  } catch (error) {
    core.warning(`Could not parse build matrix: ${error.message}`);
  }

  const safeMachineName = (machine) => machine.replace(/[^A-Za-z0-9._-]/g, "-");
  const expectedDiffEntries = (buildMatrix.include || [])
    .filter((entry) => entry.diff_machine)
    .map((entry) => ({
      key: `${entry.diff_order}-${safeMachineName(entry.diff_machine)}`,
      machine: entry.diff_machine,
      name: entry.name,
    }));

  const artifactKeys = new Set();
  let packageChangeEntries = [];
  let sizeOnlyEntries = [];
  let unchangedEntries = [];
  if (fs.existsSync(diffDir)) {
    const files = fs.readdirSync(diffDir).sort();
    for (const name of files) {
      const match = name.match(
        /^(?:changed|package-or-config|size-only|unchanged)-(.+)\.(?:md|txt)$/,
      );
      if (match) {
        artifactKeys.add(match[1]);
      }
    }
    packageChangeEntries = files
      .filter((name) => /^(?:changed|package-or-config)-.+\.md$/.test(name))
      .map((name) =>
        fs.readFileSync(path.join(diffDir, name), "utf8").trim()
      )
      .filter(Boolean);
    sizeOnlyEntries = files
      .filter((name) => /^size-only-.+\.md$/.test(name))
      .map((name) =>
        fs.readFileSync(path.join(diffDir, name), "utf8").trim()
      )
      .filter(Boolean);
    unchangedEntries = files
      .filter((name) => name.endsWith(".txt"))
      .flatMap((name) =>
        fs
          .readFileSync(path.join(diffDir, name), "utf8")
          .split(/\r?\n/)
          .map((line) => line.trim())
          .filter(Boolean)
      );
  }
  const missingEntries = expectedDiffEntries.filter(
    (entry) => !artifactKeys.has(entry.key),
  );
  if (missingEntries.length > 0) {
    core.notice(
      `Skipping config diff comment because ${missingEntries.length} expected diff artifact(s) were not downloaded.`,
    );
    for (const entry of missingEntries) {
      core.notice(`Missing config diff artifact for ${entry.name} (${entry.machine}).`);
    }
    return;
  }

  const baseSha = env.BASE_SHA;
  const headSha = env.HEAD_SHA;
  const prHeadSha = env.PR_HEAD_SHA;
  const runUrl = env.RUN_URL;
  const maxCommentLength = 60000;
  const maxComments = 10;
  const chunkLength = 59000;
  const commentMarker = "<!-- nix-config-diffs-comment -->";
  const commentSignature =
    "Advisory output from `nix run .#diff -- --details <machine> <base> <head>`.";
  const shouldAutoMerge =
    expectedDiffEntries.length > 0 && packageChangeEntries.length === 0;

  const isConfigDiffComment = (body) =>
    body.includes(commentMarker) ||
    (body.startsWith("## Config diffs") && body.includes(commentSignature));
  const normalizeLogin = (login) => (login || "").replace(/\[bot\]$/, "");

  const fetchBotLogin = async () => {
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
  };

  const fetchPullRequestComments = async () => {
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
          owner,
          repo,
          number: context.payload.pull_request.number,
          cursor,
        },
      );

      const connection = result.repository.pullRequest.comments;
      comments.push(...connection.nodes);
      hasNextPage = connection.pageInfo.hasNextPage;
      cursor = connection.pageInfo.endCursor;
    }

    return comments;
  };

  const markPreviousConfigDiffCommentsObsolete = async () => {
    let previousComments = [];
    try {
      const botLogin = await fetchBotLogin();
      const comments = await fetchPullRequestComments();
      previousComments = comments.filter(
        (comment) =>
          !comment.isMinimized &&
          normalizeLogin(comment.author?.login) === normalizeLogin(botLogin) &&
          isConfigDiffComment(comment.body || ""),
      );
    } catch (error) {
      core.warning(`Could not inspect previous config diff comments: ${error.message}`);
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
  };

  const isDailyFlakeInputUpdatePullRequest = async () => {
    if (pull.data.head.ref !== "ci/flake-update") {
      return false;
    }

    if (pull.data.title !== "flake: update inputs") {
      return false;
    }

    const body = pull.data.body || "";
    if (
      !body.includes("Automated update of flake inputs.") ||
      !body.includes("Trigger: schedule")
    ) {
      return false;
    }

    const files = await github.paginate(github.rest.pulls.listFiles, {
      owner,
      repo,
      pull_number: context.payload.pull_request.number,
      per_page: 100,
    });
    const changedPaths = files.map((file) => file.filename).sort();
    return changedPaths.length === 1 && changedPaths[0] === ".tack/pins.lock.json";
  };

  const enableAutoMerge = async () => {
    if (!shouldAutoMerge) {
      if (packageChangeEntries.length > 0) {
        core.notice("Skipping auto-merge because major config diff changes were detected.");
      } else {
        core.notice("Skipping auto-merge because the matrix has no config diff-capable targets.");
      }
      return;
    }

    let dailyFlakeInputUpdate = false;
    try {
      dailyFlakeInputUpdate = await isDailyFlakeInputUpdatePullRequest();
    } catch (error) {
      core.warning(`Could not identify daily flake update pull request: ${error.message}`);
      return;
    }
    if (!dailyFlakeInputUpdate) {
      core.notice("Skipping auto-merge because this is not a scheduled flake input update PR.");
      return;
    }

    if (pull.data.draft) {
      core.notice("Skipping auto-merge because the pull request is a draft.");
      return;
    }

    if (pull.data.state !== "open") {
      core.notice(`Skipping auto-merge because the pull request is ${pull.data.state}.`);
      return;
    }

    try {
      await github.graphql(
        `
          mutation($pullRequestId: ID!) {
            enablePullRequestAutoMerge(input: {pullRequestId: $pullRequestId}) {
              pullRequest {
                number
                autoMergeRequest {
                  enabledAt
                }
              }
            }
          }
        `,
        { pullRequestId: pull.data.node_id },
      );
      core.notice("Enabled auto-merge because no major config diff changes were detected.");
    } catch (error) {
      core.warning(`Could not enable auto-merge: ${error.message}`);
    }
  };

  const truncateBlock = (block, limit) => {
    if (block.length <= limit) {
      return block;
    }

    const summary = block.match(/<summary>([^<]*)<\/summary>/)?.[1] || "diff";
    const fenceStart = block.indexOf("```diff\n");
    const fenceEnd = block.lastIndexOf("\n```");
    const content =
      fenceStart >= 0 && fenceEnd > fenceStart
        ? block.slice(fenceStart + "```diff\n".length, fenceEnd)
        : block;
    const detailsOpen = block.startsWith("<details open>") ? " open" : "";
    const prefix = `<details${detailsOpen}>\n<summary>${summary}</summary>\n\n\`\`\`diff\n`;
    const suffix =
      "\n\n[truncated; full output is available in the workflow artifacts.]\n```\n\n</details>";

    if (prefix.length + suffix.length >= limit) {
      return `[diff output for ${summary} truncated; see workflow artifacts]`.slice(
        0,
        limit,
      );
    }

    return `${prefix}${content.slice(0, limit - prefix.length - suffix.length)}${suffix}`;
  };

  const chunks = [""];
  const appendBlock = (block) => {
    const normalized = truncateBlock(stripVTControlCharacters(block), chunkLength);
    const current = chunks[chunks.length - 1];

    if (!current) {
      chunks[chunks.length - 1] = normalized;
      return;
    }

    if (current.length + 2 + normalized.length <= chunkLength) {
      chunks[chunks.length - 1] = `${current}\n\n${normalized}`;
      return;
    }

    chunks.push(normalized);
  };

  appendBlock("### Major changes");
  if (packageChangeEntries.length > 0) {
    for (const entry of packageChangeEntries) {
      appendBlock(entry);
    }
  } else if (expectedDiffEntries.length > 0) {
    appendBlock("_None._");
  } else {
    appendBlock("_The build matrix has no config diff-capable target._");
  }

  appendBlock("### Minor changes");
  if (sizeOnlyEntries.length > 0) {
    for (const entry of sizeOnlyEntries) {
      appendBlock(entry);
    }
  } else {
    appendBlock("_None._");
  }

  appendBlock("### No changes");
  if (unchangedEntries.length > 0) {
    appendBlock(
      unchangedEntries.map((entry) => `- ${entry}`).join("\n"),
    );
  } else {
    appendBlock("_None._");
  }

  const rawChunks = chunks.filter(Boolean);
  const omittedChunks = Math.max(0, rawChunks.length - maxComments);
  const visibleChunks = rawChunks.slice(0, maxComments);
  if (omittedChunks > 0) {
    visibleChunks[maxComments - 1] = [
      visibleChunks[maxComments - 1],
      "",
      `[${omittedChunks} additional comment part(s) omitted; full output is available in the workflow artifacts.]`,
    ].join("\n");
  }

  const bodies = visibleChunks.map((chunk, index) => {
    const part =
      rawChunks.length > 1
        ? ` (part ${index + 1}/${Math.min(rawChunks.length, maxComments)})`
        : "";
    const header = [
      commentMarker,
      `## Config diffs${part}`,
      "",
      `Base: \`${baseSha}\``,
      `Head: \`${headSha}\``,
      `PR head: \`${prHeadSha}\``,
      `Run: ${runUrl}`,
      "",
      commentSignature,
      "",
    ].join("\n");
    const body = `${header}${chunk}`;

    if (body.length > maxCommentLength) {
      return `${body.slice(
        0,
        maxCommentLength - 100,
      )}\n\n[truncated; full output is available in the workflow artifacts.]`;
    }

    return body;
  });

  await markPreviousConfigDiffCommentsObsolete();

  for (const body of bodies) {
    await github.rest.issues.createComment({
      owner,
      repo,
      issue_number: context.payload.pull_request.number,
      body,
    });
  }

  await enableAutoMerge();
};
