"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { stripVTControlCharacters } = require("node:util");

const maxCommentLength = 60000;
const maxComments = 10;
const chunkLength = 59000;
const commentMarker = "<!-- nix-config-diffs-comment -->";
const commentSignature =
  "Advisory output from `nix run .#diff -- --details <machine> <base> <head>`.";

const isConfigDiffComment = (body) =>
  body.includes(commentMarker) ||
  (body.startsWith("## Config diffs") && body.includes(commentSignature));

function readReport(diffDir, matrix, core) {
  let targets = [];
  try {
    const { include = [] } = JSON.parse(matrix || "{}");
    targets = include.filter((entry) => entry.diff_machine);
  } catch (error) {
    core.warning(`Could not parse build matrix: ${error.message}`);
  }

  const major = [];
  const minor = [];
  const unchanged = [];
  const keys = new Set();
  const files = fs.existsSync(diffDir) ? fs.readdirSync(diffDir).sort() : [];
  for (const file of files) {
    const match = file.match(
      /^(changed|package-or-config|size-only|unchanged)-(.+)\.(md|txt)$/,
    );
    if (!match) {
      continue;
    }

    const [, type, key, extension] = match;
    const expectedExtension = type === "unchanged" ? "txt" : "md";
    const text = fs.readFileSync(path.join(diffDir, file), "utf8").trim();
    // An incomplete report must never count as evidence for auto-merge.
    if (!text || extension !== expectedExtension) {
      core.warning(`Invalid config diff artifact: ${file}`);
      return;
    }

    keys.add(key);
    if (type === "unchanged") {
      unchanged.push(
        ...text
          .split(/\r?\n/)
          .map((line) => line.trim())
          .filter(Boolean),
      );
    } else {
      const entries = type === "size-only" ? minor : major;
      entries.push(text);
    }
  }

  const missing = targets.filter(({ diff_order, diff_machine }) => {
    const machine = diff_machine.replace(/[^A-Za-z0-9._-]/g, "-");
    return !keys.has(`${diff_order}-${machine}`);
  });
  if (missing.length) {
    for (const entry of missing) {
      core.notice(
        `Missing config diff artifact for ${entry.name} (${entry.diff_machine}).`,
      );
    }
    return;
  }

  return { major, minor, unchanged, hasTargets: targets.length > 0 };
}

function truncateBlock(block, limit) {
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
}

function reportBlocks({ major, minor, unchanged, hasTargets }) {
  const noMajor = hasTargets
    ? "_None._"
    : "_The build matrix has no config diff-capable target._";
  return [
    "### Major changes",
    ...(major.length ? major : [noMajor]),
    "### Minor changes",
    ...(minor.length ? minor : ["_None._"]),
    "### No changes",
    unchanged.length
      ? unchanged.map((name) => `- ${name}`).join("\n")
      : "_None._",
  ];
}

function splitComments(blocks) {
  const chunks = [];
  for (const block of blocks) {
    const text = truncateBlock(stripVTControlCharacters(block), chunkLength);
    const current = chunks.at(-1);
    if (current && current.length + 2 + text.length <= chunkLength) {
      chunks[chunks.length - 1] += `\n\n${text}`;
    } else {
      chunks.push(text);
    }
  }

  const visible = chunks.slice(0, maxComments);
  const omitted = chunks.length - visible.length;
  if (omitted) {
    visible[maxComments - 1] +=
      `\n\n[${omitted} additional comment part(s) omitted; full output is available in the workflow artifacts.]`;
  }
  return visible;
}

function renderComments(report, env) {
  const chunks = splitComments(reportBlocks(report));
  return chunks.map((chunk, index) => {
    const part =
      chunks.length > 1 ? ` (part ${index + 1}/${chunks.length})` : "";
    const header = [
      commentMarker,
      `## Config diffs${part}`,
      "",
      `Base: \`${env.BASE_SHA}\``,
      `Head: \`${env.HEAD_SHA}\``,
      `PR head: \`${env.PR_HEAD_SHA}\``,
      `Run: ${env.RUN_URL}`,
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
}

module.exports = { readReport, renderComments, isConfigDiffComment };
