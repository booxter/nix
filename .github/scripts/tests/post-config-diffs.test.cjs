"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const {
  postConfigDiffs,
  autoMergeSkipReason,
} = require("../post-config-diffs.cjs");

const scheduled = {
  node_id: "pr",
  changed_files: 1,
  base: { sha: "base" },
  merge_commit_sha: "merge",
  head: { sha: "current", ref: "ci/flake-update", repo: { id: 1 } },
  title: "flake: update inputs",
  body: "Automated update of flake inputs.\nTrigger: schedule",
  draft: false,
  state: "open",
};

const lock = { filename: ".tack/pins.lock.json" };

test("only open scheduled lock updates with complete, non-major diffs qualify", () => {
  const report = { hasTargets: true, major: [] };
  assert.equal(autoMergeSkipReason(scheduled, report, [lock]), null);
  const schema = { filename: "nixos/_mixins/bazarr/schema.json" };
  for (const files of [[], [schema], [lock, schema]]) {
    assert.ok(autoMergeSkipReason(scheduled, report, files));
  }
  for (const change of [
    { draft: true },
    { state: "closed" },
    { title: "unrelated" },
    { body: null },
    { body: "Automated update of flake inputs.\nTrigger: workflow_dispatch" },
    { head: { ref: "feature" } },
  ]) {
    assert.ok(autoMergeSkipReason({ ...scheduled, ...change }, report, [lock]));
  }
  assert.ok(
    autoMergeSkipReason(scheduled, { ...report, hasTargets: false }, [lock]),
  );
  assert.ok(
    autoMergeSkipReason(scheduled, { ...report, major: ["change"] }, [lock]),
  );
});

const old = {
  id: "old",
  author: { login: "github-actions[bot]" },
  body: "<!-- nix-config-diffs-comment -->",
};

const unchanged = {
  base: "base",
  head: "current",
  merge: "merge",
  machine: "frame",
  classification: "unchanged",
  status: 0,
  stdout: "",
};

async function run(
  t,
  {
    artifacts = [unchanged],
    matrix = JSON.stringify({
      include: [{ name: "frame", diff_machine: "frame" }],
    }),
    head = "current",
    pages = [[old]],
    failPart,
    result = { posted: [], minimized: [] },
  } = {},
) {
  const diffDir = await fs.mkdtemp(path.join(os.tmpdir(), "config-diffs-"));
  t.after(() => fs.rm(diffDir, { recursive: true, force: true }));
  for (const [i, artifact] of artifacts.entries()) {
    await fs.writeFile(
      path.join(diffDir, i + ".json"),
      JSON.stringify(artifact),
    );
  }

  const github = {
    rest: {
      pulls: {
        get: async () => ({ data: scheduled }),
        listFiles: async () => ({ data: [lock] }),
      },
      issues: {
        async createComment({ body }) {
          if (result.posted.length + 1 === failPart) {
            throw new Error("publication failed");
          }
          result.posted.push(body);
        },
      },
    },
    async graphql(query, variables) {
      if (variables.subjectId) {
        result.minimized.push(variables.subjectId);
        return;
      }
      if (variables.pullRequestId) {
        result.autoMerge = variables.pullRequestId;
        return;
      }
      const index = Number(variables.cursor);
      const comments = {
        nodes: pages[index],
        pageInfo: {
          hasNextPage: index + 1 < pages.length,
          endCursor: String(index + 1),
        },
      };
      return {
        viewer: { login: "github-actions" },
        repository: { pullRequest: { comments } },
      };
    },
  };

  await postConfigDiffs({
    github,
    context: {
      repo: { owner: "example", repo: "nix" },
      payload: {
        workflow_run: {
          head_repository: { id: 1 },
          head_branch: "ci/flake-update",
          head_sha: head,
          pull_requests: [{ number: 1 }],
        },
      },
    },
    core: {
      notice() {},
      warning(message) {
        result.warning = message;
      },
    },
    env: { BUILD_MATRIX: matrix },
    diffDir,
  });
  return result;
}

test("only previous visible reports from this bot are minimized across pages", async (t) => {
  const result = await run(t, {
    pages: [
      [
        { ...old, id: "hidden", isMinimized: true },
        { ...old, id: "human", author: { login: "user" } },
      ],
      [old, { ...old, id: "other", body: "unrelated" }],
    ],
  });
  assert.deepEqual(result.minimized, ["old"]);
  assert.equal(result.posted.length, 1);
  assert.equal(result.autoMerge, "pr");
  assert.equal(result.warning, undefined);
});

test("a partial publication leaves the previous report visible and skips auto-merge", async (t) => {
  const result = { posted: [], minimized: [] };
  const minor = {
    ...unchanged,
    classification: "minor",
    stdout: "x".repeat(70000),
  };
  await assert.rejects(
    run(t, { artifacts: [minor], failPart: 2, result }),
    /publication failed/,
  );
  assert.equal(result.posted.length, 1);
  assert.deepEqual(result.minimized, []);
  assert.equal(result.autoMerge, undefined);
});

test("stale runs and invalid or missing input leave the PR untouched", async (t) => {
  for (const options of [
    { head: "older" },
    { matrix: "bad json" },
    { matrix: "{}" },
    { matrix: '{"include":[{}]}' },
    { artifacts: [] },
  ]) {
    const result = await run(t, options);
    assert.deepEqual(result.minimized, []);
    assert.deepEqual(result.posted, []);
    assert.equal(result.autoMerge, undefined);
  }
});

test("invalid artifacts cannot authorize auto-merge", async (t) => {
  for (const artifacts of [
    [{}],
    [{ ...unchanged, base: "stale" }],
    [{ ...unchanged, head: "stale" }],
    [{ ...unchanged, merge: "stale" }],
    [{ ...unchanged, classification: "unknown" }],
    [{ ...unchanged, classification: "major" }],
    [{ ...unchanged, status: 1 }],
    [unchanged, unchanged],
    [unchanged, { ...unchanged, machine: "other" }],
  ]) {
    const result = await run(t, { artifacts });
    assert.ok(result.warning);
    assert.deepEqual(result.posted, []);
    assert.equal(result.autoMerge, undefined);
  }
});

test("diff failures are visible and block auto-merge", async (t) => {
  const error = {
    ...unchanged,
    status: 1,
    classification: "error",
    stderr: "timeout",
  };
  const result = await run(t, { artifacts: [error] });
  assert.match(
    result.posted[0],
    /### Major changes[\s\S]*failed with exit code 1[\s\S]*timeout/,
  );
  assert.equal(result.autoMerge, undefined);
});
