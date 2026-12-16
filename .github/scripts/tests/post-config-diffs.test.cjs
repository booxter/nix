"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const postConfigDiffs = require("../post-config-diffs.cjs");

async function fixture(t, machines = ["frame"]) {
  const diffDir = await fs.mkdtemp(path.join(os.tmpdir(), "config-diffs-"));
  t.after(() => fs.rm(diffDir, { recursive: true, force: true }));

  const pull = {
    node_id: "pr",
    head: { sha: "current", ref: "ci/flake-update" },
    title: "flake: update inputs",
    body: "Automated update of flake inputs.\nTrigger: schedule",
    draft: false,
    state: "open",
  };
  const files = [{ filename: ".tack/pins.lock.json" }];
  const posted = [];
  const previous = [];
  const minimized = [];
  const warnings = [];
  const github = {
    rest: {
      pulls: {
        async get() {
          return { data: pull };
        },
        async listFiles() {
          return { data: files };
        },
      },
      issues: {
        async createComment({ body }) {
          posted.push(body);
        },
      },
    },
    async paginate(endpoint) {
      return (await endpoint()).data;
    },
    async graphql(query, variables) {
      if (query.includes("viewer")) {
        return { viewer: { login: "github-actions" } };
      }
      if (query.includes("comments(")) {
        const comments = { nodes: previous, pageInfo: { hasNextPage: false } };
        return { repository: { pullRequest: { comments } } };
      }
      if (query.includes("minimizeComment")) {
        minimized.push(variables.subjectId);
        return;
      }
      if (query.includes("enablePullRequestAutoMerge")) {
        pull.autoMerge = variables.pullRequestId;
        return;
      }
      throw new Error("Unknown GraphQL operation");
    },
  };

  const include = machines.map((name, index) => ({
    name,
    diff_machine: name,
    diff_order: String(index).padStart(3, "0"),
  }));
  const options = {
    github,
    context: {
      repo: { owner: "example", repo: "nix" },
      payload: { pull_request: { number: 1 } },
    },
    core: {
      notice() {},
      warning(message) {
        warnings.push(message);
      },
    },
    env: {
      BUILD_MATRIX: JSON.stringify({ include }),
      BASE_SHA: "base",
      HEAD_SHA: "merge",
      PR_HEAD_SHA: "current",
      RUN_URL: "https://example.org/run",
    },
    diffDir,
  };
  return {
    pull,
    files,
    posted,
    previous,
    minimized,
    warnings,
    async run(artifacts = {}) {
      for (const [name, text] of Object.entries(artifacts)) {
        await fs.writeFile(path.join(diffDir, name), text);
      }
      await postConfigDiffs(options);
    },
  };
}

test("comments group changes, strip terminal colors and block auto-merge on major changes", async (t) => {
  const f = await fixture(t, ["frame", "mair", "gw"]);
  await f.run({
    "package-or-config-000-frame.md": "diff failed\n\x1b[33m!\x1b[0m timeout",
    "size-only-001-mair.md": "mair +2 MiB",
    "unchanged-002-gw.txt": "gw",
  });

  assert.equal(f.posted.length, 1);
  const [body] = f.posted;
  assert.match(body, /PR head: `current`/);
  assert.ok(body.includes("### Major changes\n\ndiff failed\n! timeout"));
  assert.ok(body.includes("### Minor changes\n\nmair +2 MiB"));
  assert.ok(body.includes("### No changes\n\n- gw"));
  assert.equal(f.pull.autoMerge, undefined);
  assert.deepEqual(f.warnings, []);
});

test("only visible config diffs from the same bot are marked outdated", async (t) => {
  const f = await fixture(t);
  const old = {
    id: "old",
    author: { login: "github-actions[bot]" },
    body: "<!-- nix-config-diffs-comment -->",
  };
  f.previous.push(
    old,
    { ...old, id: "hidden", isMinimized: true },
    { ...old, id: "human", author: { login: "user" } },
    { ...old, id: "unrelated", body: "Other report" },
  );
  await f.run({ "size-only-000-frame.md": "frame +1 MiB" });

  assert.deepEqual(f.minimized, ["old"]);
  assert.equal(f.pull.autoMerge, "pr");
});

test("stale runs and incomplete artifacts leave the PR untouched", async (t) => {
  for (const stale of [true, false]) {
    const f = await fixture(t);
    f.previous.push({
      id: "old",
      author: { login: "github-actions" },
      body: "<!-- nix-config-diffs-comment -->",
    });
    if (stale) {
      f.pull.head.sha = "newer";
    }
    await f.run(stale ? { "unchanged-000-frame.txt": "frame" } : {});

    assert.deepEqual(f.posted, []);
    assert.deepEqual(f.minimized, []);
    assert.equal(f.pull.autoMerge, undefined);
  }
});

test("empty or mislabeled diffs cannot authorize auto-merge", async (t) => {
  for (const artifacts of [
    { "package-or-config-000-frame.md": "" },
    { "size-only-000-frame.md": " \n" },
    { "unchanged-000-frame.md": "frame" },
    { "package-or-config-000-frame.txt": "major change" },
  ]) {
    const f = await fixture(t);
    await f.run(artifacts);
    assert.equal(f.pull.autoMerge, undefined);
    assert.deepEqual(f.posted, []);
  }
});

test("auto-merge requires an open scheduled lock-only update with diff targets", async (t) => {
  const unchanged = { "unchanged-000-frame.txt": "frame" };
  for (const change of [
    { draft: true },
    { state: "closed" },
    { body: "Automated update of flake inputs.\nTrigger: workflow_dispatch" },
    { head: { sha: "current", ref: "feature" } },
  ]) {
    const f = await fixture(t);
    Object.assign(f.pull, change);
    await f.run(unchanged);
    assert.equal(f.pull.autoMerge, undefined);
    assert.equal(f.posted.length, 1);
  }

  const extraFile = await fixture(t);
  extraFile.files.push({ filename: "nixos/_mixins/bazarr/schema.json" });
  await extraFile.run(unchanged);
  assert.equal(extraFile.pull.autoMerge, undefined);

  const noTargets = await fixture(t, []);
  await noTargets.run();
  assert.equal(noTargets.pull.autoMerge, undefined);
});

test("large diffs keep their Markdown intact and point to the full artifact", async (t) => {
  const f = await fixture(t);
  const block =
    "<details open>\n<summary>frame</summary>\n\n```diff\n" +
    "x".repeat(70000) +
    "\n```\n\n</details>";
  await f.run({ "package-or-config-000-frame.md": block });

  assert.ok(f.posted.length > 1);
  assert.ok(f.posted.every((body) => body.length <= 60000));
  const truncated = f.posted.find((body) =>
    body.includes("<summary>frame</summary>"),
  );
  assert.ok(truncated.includes("truncated; full output is available"));
  assert.ok(truncated.includes("\n```\n\n</details>"));
});
