"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { stripVTControlCharacters } = require("node:util");
const codeBlock = require("./markdown.cjs");

const maxCommentLength = 60000;
const maxComments = 10;
const commentMarker = "<!-- nix-config-diffs-comment -->";
const omitted =
  "\n\n[Additional diffs omitted. Full output is available in the workflow artifacts.]";

function validDiff({ classification, output, error }) {
  if (typeof output !== "string") {
    return false;
  }
  if (classification === "error") {
    return typeof error === "string" && error.trim().length > 0;
  }
  return (
    error == null &&
    (classification === "unchanged" ||
      (["major", "minor"].includes(classification) && output.trim().length > 0))
  );
}

function validRevision(revision) {
  return typeof revision === "string" && /^[0-9a-f]{40}$/.test(revision);
}

function readReport(diffDir, inventory, head, attempt) {
  const targets = Object.entries(JSON.parse(inventory));
  if (
    !targets.length ||
    targets.some(
      ([machine, name]) => !machine || typeof name !== "string" || !name,
    )
  ) {
    throw new Error("Invalid config diff inventory");
  }
  const expected = new Map(targets);
  const report = {
    // Comments describe this CI run even if the PR has since changed or closed.
    base: null,
    merge: null,
    major: [],
    minor: [],
    unchanged: [],
    problems: [],
  };
  const folders = fs.existsSync(diffDir) ? fs.readdirSync(diffDir) : [];
  for (const folder of folders) {
    let diff;
    try {
      diff = JSON.parse(
        fs.readFileSync(path.join(diffDir, folder, "report.json"), "utf8"),
      );
      if (
        !validDiff(diff) ||
        typeof diff.machine !== "string" ||
        !/^[\w.-]+$/.test(diff.machine) ||
        folder !== "config-diff-" + diff.machine ||
        diff.head !== head ||
        !validRevision(diff.base) ||
        !validRevision(diff.merge) ||
        (report.base !== null && diff.base !== report.base) ||
        (report.merge !== null && diff.merge !== report.merge)
      ) {
        throw new Error("Invalid comparison");
      }
    } catch {
      report.problems.push("Ignored an invalid or stale comparison.");
      continue;
    }

    const name = expected.get(diff.machine);
    if (
      name &&
      (!Number.isInteger(diff.attempt) || diff.attempt !== attempt(name))
    ) {
      continue;
    }
    if (!name) {
      report.problems.push(`Unexpected target: ${diff.machine}`);
    }
    report.base = diff.base;
    report.merge = diff.merge;
    expected.delete(diff.machine);
    const group =
      diff.classification === "error" ? "major" : diff.classification;
    report[group].push({ ...diff, name: name ?? diff.machine });
  }
  for (const name of expected.values()) {
    report.problems.push(`Missing comparison: ${name}`);
  }
  return report;
}

function renderDiff(diff, limit) {
  const open = diff.classification === "minor" ? "" : " open";
  const prefix = `<details${open}>\n<summary>${diff.name}</summary>\n\n`;
  const end = "\n\n</details>";
  const text = diff.error
    ? `Diff generation failed: ${diff.error}\n\n${diff.output}`
    : diff.output;
  const output = stripVTControlCharacters(text).trimEnd();
  const block = codeBlock(output, {
    language: "diff",
    limit: limit - prefix.length - end.length,
    suffix:
      "\n\n[truncated; full output is available in the workflow artifacts.]",
  });
  return prefix + block + end;
}

function reportBlocks({ major, minor, unchanged, problems = [] }, limit) {
  const blocks = [];
  if (problems.length) {
    blocks.push("### Incomplete comparison\n\n" + problems.join("\n"));
  }
  function section(title, entries) {
    const heading = `### ${title}\n\n`;
    if (!entries.length) {
      blocks.push(heading + "_None._");
      return;
    }
    for (const [index, diff] of entries.entries()) {
      const prefix = index === 0 ? heading : "";
      blocks.push(prefix + renderDiff(diff, limit - prefix.length));
    }
  }

  section("Major changes", major);
  section("Minor changes", minor);
  const names = unchanged.map(({ name }) => `- ${name}`).join("\n");
  blocks.push("### No changes\n\n" + (names || "_None._"));
  return blocks;
}

function header(env, part, total) {
  const number = total > 1 ? ` (part ${part}/${total})` : "";
  return [
    commentMarker,
    `## Config diffs${number}`,
    "",
    `Base: \`${env.BASE_SHA}\``,
    `Head: \`${env.HEAD_SHA}\``,
    `PR head: \`${env.PR_HEAD_SHA}\``,
    `Run: ${env.RUN_URL}`,
    "",
    "Advisory output from \`nix run .#diff -- --details <machine> <base> <head>\`.",
    "",
    "",
  ].join("\n");
}

function renderComments(report, env) {
  // Reserve the longest part label and omission notice before formatting fences.
  const limit =
    maxCommentLength -
    header(env, maxComments, maxComments).length -
    omitted.length;
  const chunks = [];
  for (const block of reportBlocks(report, limit)) {
    const last = chunks.length - 1;
    if (last >= 0 && chunks[last].length + 2 + block.length <= limit) {
      chunks[last] += "\n\n" + block;
    } else if (chunks.length === maxComments) {
      chunks[last] += omitted;
      break;
    } else {
      chunks.push(block);
    }
  }
  return chunks.map((chunk, i) => header(env, i + 1, chunks.length) + chunk);
}

module.exports = { readReport, renderComments, commentMarker };
