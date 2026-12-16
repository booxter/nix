"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { renderComments } = require("../config-diff-report.cjs");

const env = {
  BASE_SHA: "base",
  HEAD_SHA: "merge",
  PR_HEAD_SHA: "current",
  RUN_URL: "https://example.org/run",
};

function render(major, minor = [], unchanged = []) {
  return renderComments({ major, minor, unchanged, hasTargets: true }, env);
}

test("diffs keep their grouping and literal output without terminal colors", () => {
  const [body] = render(
    [{ name: "frame", stdout: "\x1b[33m!\x1b[0m timeout\n```\n# literal" }],
    [{ name: "mair", classification: "minor", stdout: "+2 MiB" }],
    [{ name: "gw" }],
  );
  assert.match(body, /PR head: `current`/);
  assert.ok(
    body.includes(
      "### Major changes\n\n<details open>\n<summary>frame</summary>",
    ),
  );
  assert.ok(body.includes("````diff\n! timeout\n```\n# literal\n````"));
  assert.ok(
    body.includes("### Minor changes\n\n<details>\n<summary>mair</summary>"),
  );
  assert.ok(body.includes("### No changes\n\n- gw"));
});

test("large diffs stay with their headings and close their Markdown fences", () => {
  const parts = render([{ name: "frame", stdout: "x".repeat(70000) }]);
  assert.ok(parts[0].includes("### Major changes\n\n<details open>"));
  assert.ok(parts[0].includes("truncated; full output is available"));
  assert.ok(parts[0].endsWith("\n```\n\n</details>"));
  assert.ok(parts.every((body) => body.length <= 60000));
});

test("the last visible part points to omitted diffs", () => {
  const parts = render(
    Array.from({ length: 12 }, (_, i) => ({
      name: "host" + i,
      stdout: "x".repeat(61000),
    })),
  );
  assert.equal(parts.length, 10);
  assert.ok(parts.every((body) => body.length <= 60000));
  assert.ok(parts.at(-1).includes("part 10/10"));
  assert.ok(parts.at(-1).includes("Additional diffs omitted"));
});
