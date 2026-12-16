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

  const include = machines.map((name) => ({
    name,
    diff_machine: name,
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
    env: options.env,
    async run(artifacts = {}) {
      for (const [name, text] of Object.entries(artifacts)) {
        await fs.writeFile(path.join(diffDir, name), JSON.stringify(text));
      }
      await postConfigDiffs(options);
    },
  };
}

const unchanged = {
  machine: "frame",
  classification: "unchanged",
  status: 0,
  stdout: "",
};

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
  await f.run({
    "0.json": { ...unchanged, classification: "minor", stdout: "frame +1 MiB" },
  });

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
    await f.run(stale ? { "0.json": unchanged } : {});

    assert.deepEqual(f.posted, []);
    assert.deepEqual(f.minimized, []);
    assert.equal(f.pull.autoMerge, undefined);
  }
});

test("invalid reports never publish or authorize auto-merge", async (t) => {
  for (const artifacts of [
    { "0.json": {} },
    { "0.json": { ...unchanged, classification: "unknown" } },
    { "0.json": { ...unchanged, classification: "major" } },
    { "0.json": { ...unchanged, status: 1 } },
    { "0.json": unchanged, "1.json": unchanged },
    { "0.json": unchanged, "1.json": { ...unchanged, machine: "other" } },
  ]) {
    const f = await fixture(t);
    await f.run(artifacts);
    assert.equal(f.pull.autoMerge, undefined);
    assert.deepEqual(f.posted, []);
    assert.equal(f.warnings.length, 1);
  }

  for (const matrix of ["invalid", "{}", '{"include":[{}]}']) {
    const f = await fixture(t);
    f.env.BUILD_MATRIX = matrix;
    await f.run();
    assert.deepEqual(f.posted, []);
    assert.equal(f.pull.autoMerge, undefined);
  }
});

test("diff failures are visible and block auto-merge", async (t) => {
  const f = await fixture(t);
  await f.run({
    "0.json": {
      ...unchanged,
      status: 1,
      classification: "error",
      stderr: "timeout",
    },
  });
  assert.match(
    f.posted[0],
    /### Major changes[\s\S]*failed with exit code 1[\s\S]*timeout/,
  );
  assert.equal(f.pull.autoMerge, undefined);
});

test("auto-merge requires an open scheduled lock-only update with diff targets", async (t) => {
  const artifacts = { "0.json": unchanged };
  for (const change of [
    { draft: true },
    { state: "closed" },
    { body: "Automated update of flake inputs.\nTrigger: workflow_dispatch" },
    { head: { sha: "current", ref: "feature" } },
  ]) {
    const f = await fixture(t);
    Object.assign(f.pull, change);
    await f.run(artifacts);
    assert.equal(f.pull.autoMerge, undefined);
    assert.equal(f.posted.length, 1);
  }

  const extraFile = await fixture(t);
  extraFile.files.push({ filename: "nixos/_mixins/bazarr/schema.json" });
  await extraFile.run(artifacts);
  assert.equal(extraFile.pull.autoMerge, undefined);

  const noTargets = await fixture(t, []);
  await noTargets.run();
  assert.equal(noTargets.pull.autoMerge, undefined);
});
