"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { postConfigDiffs } = require("../post-config-diffs.cjs");
const {
  autoMergeSkipReason,
  enableAutoMerge,
} = require("../merge-config-update.cjs");

const baseSha = "b".repeat(40);
const headSha = "c".repeat(40);
const mergeSha = "d".repeat(40);

const scheduled = {
  number: 1,
  node_id: "pr",
  changed_files: 1,
  user: { id: 361324065, type: "Bot" },
  base: { sha: baseSha, ref: "master", repo: { id: 1 } },
  merge_commit_sha: mergeSha,
  head: { sha: headSha, ref: "ci/flake-update", repo: { id: 1 } },
  title: "flake: update inputs",
  body: "<!-- scheduled-flake-update -->\nUpdated inputs",
  draft: false,
  state: "open",
};

const lock = { filename: ".tack/pins.lock.json" };

test("only open scheduled lock updates qualify for auto-merge", () => {
  assert.equal(autoMergeSkipReason(scheduled, [lock]), null);
  const edited = {
    ...scheduled,
    title: "Updated inputs",
    body: "<!-- scheduled-flake-update -->\r\nNew wording",
  };
  assert.equal(autoMergeSkipReason(edited, [lock]), null);
  const schema = { filename: "nixos/_mixins/bazarr/schema.json" };
  for (const files of [[], [schema], [lock, schema]]) {
    assert.ok(autoMergeSkipReason(scheduled, files));
  }
  for (const change of [
    { user: { id: 42, type: "Bot" } },
    { user: { id: 361324065, type: "User" } },
    { base: { ...scheduled.base, ref: "other" } },
    { head: { ...scheduled.head, repo: { id: 2 } } },
    { draft: true },
    { state: "closed" },
    { body: "Automated update of flake inputs.\nTrigger: schedule" },
    { body: null },
    { body: "Automated update of flake inputs.\nTrigger: workflow_dispatch" },
    { head: { ...scheduled.head, ref: "feature" } },
  ]) {
    assert.ok(autoMergeSkipReason({ ...scheduled, ...change }, [lock]));
  }
});

const old = {
  id: "old",
  author: { login: "github-actions[bot]" },
  body: "<!-- nix-config-diffs-comment -->",
};

const unchanged = {
  attempt: 1,
  base: baseSha,
  head: headSha,
  merge: mergeSha,
  machine: "frame",
  classification: "unchanged",
  output: "",
};

async function run(
  t,
  {
    artifacts = [unchanged],
    conclusion = "success",
    jobs,
    matrix = JSON.stringify({ frame: "frame" }),
    head = headSha,
    pull = scheduled,
    associated = true,
    associatedPulls = [pull],
    pages = [[old]],
    failPart,
    afterPublication = scheduled,
    result = { posted: [], minimized: [] },
  } = {},
) {
  const diffDir = await fs.mkdtemp(path.join(os.tmpdir(), "config-diffs-"));
  t.after(() => fs.rm(diffDir, { recursive: true, force: true }));
  for (const [i, artifact] of artifacts.entries()) {
    const name = "config-diff-" + artifact.machine;
    const folder = path.join(
      diffDir,
      artifacts.slice(0, i).some((a) => a.machine === artifact.machine)
        ? name + "-duplicate"
        : name,
    );
    await fs.mkdir(folder);
    await fs.writeFile(
      path.join(folder, "report.json"),
      JSON.stringify(artifact),
    );
  }

  const github = {
    async paginate(endpoint, parameters) {
      const { data } = await endpoint(parameters);
      return data.jobs ?? data;
    },
    rest: {
      actions: {
        listJobsForWorkflowRun: async () => ({ data: { jobs } }),
      },
      repos: {
        listPullRequestsAssociatedWithCommit: async () => ({
          data: associatedPulls.filter((pr) => pr.state === "open" || pr.merged),
        }),
      },
      pulls: {
        list: async () => ({
          data: associatedPulls.filter(
            (pr) => pr.head.repo.id === 1 && pr.head.ref === scheduled.head.ref,
          ),
        }),
        get: async () => ({
          data: result.posted.length ? afterPublication : pull,
        }),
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

  const options = {
    github,
    context: {
      repo: { owner: "example", repo: "nix" },
      payload: {
        workflow_run: {
          conclusion,
          run_attempt: jobs ? 2 : 1,
          head_repository: { id: 1, owner: { login: "example" } },
          head_branch: "ci/flake-update",
          head_sha: head,
          pull_requests: associated ? [{ number: 1 }] : [],
        },
      },
    },
    core: {
      setOutput(name, value) {
        result[name] = value;
      },
      notice() {},
      warning(message) {
        result.warning = message;
      },
    },
    env: { DIFF_TARGETS: matrix },
    diffDir,
  };
  await postConfigDiffs(options);
  if (result.candidate) {
    await enableAutoMerge({
      ...options,
      env: { PR_NUMBER: result.candidate, TESTED_MERGE: result.merge },
    });
  }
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

test("failed CI publishes valid comparisons without enabling auto-merge", async (t) => {
  const result = await run(t, { conclusion: "failure" });
  assert.equal(result.posted.length, 1);
  assert.equal(result.autoMerge, undefined);
});

test("a failed rerun publishes partial results and keeps the previous report visible", async (t) => {
  const result = await run(t, {
    conclusion: "failure",
    matrix: JSON.stringify({ frame: "frame", mair: "mair" }),
    jobs: [
      { name: "frame", run_attempt: 2 },
      { name: "mair", run_attempt: 2 },
    ],
    artifacts: [{ ...unchanged, attempt: 2 }, { ...unchanged, machine: "mair" }],
  });

  assert.match(result.posted[0], /Missing comparison: mair/);
  assert.match(result.posted[0], /No changes[\s\S]*frame/);
  assert.deepEqual(result.minimized, []);
  assert.equal(result.candidate, undefined);
});

test("closed or changed PRs still receive the diff for the tested revisions", async (t) => {
  for (const change of [
    { state: "closed", merged: true, merge_commit_sha: "final-merge" },
    { state: "closed", merged: false, merge_commit_sha: null },
    { base: { ...scheduled.base, sha: "new-base" } },
    { head: { ...scheduled.head, sha: "new-head" } },
    { merge_commit_sha: "new-merge" },
  ]) {
    for (const associated of [true, false]) {
      const result = await run(t, {
        associated,
        pull: { ...scheduled, ...change },
      });
      assert.equal(result.posted.length, 1);
      assert.ok(result.posted[0].includes("Base: `" + baseSha + "`"));
      assert.ok(result.posted[0].includes("Head: `" + mergeSha + "`"));
      assert.ok(result.posted[0].includes("PR head: `" + headSha + "`"));
      assert.match(result.posted[0], /No changes[\s\S]*frame/);
      assert.deepEqual(result.minimized, []);
      assert.equal(result.candidate, undefined);
      assert.equal(result.warning, undefined);
    }
  }
});

test("merged PRs reject artifacts for another head or inconsistent revisions", async (t) => {
  const pull = {
    ...scheduled,
    state: "closed",
    merged: true,
    merge_commit_sha: "final-merge",
  };
  for (const options of [
    { head: "older" },
    { artifacts: [{ ...unchanged, head: "older" }] },
    { artifacts: [{ ...unchanged, merge: "" }] },
  ]) {
    const result = await run(t, { pull, ...options });
    assert.deepEqual(result.posted, []);
    assert.equal(result.candidate, undefined);
  }

  for (const change of [
    { base: "e".repeat(40) },
    { merge: "e".repeat(40) },
  ]) {
    const result = await run(t, {
      pull,
      matrix: JSON.stringify({ frame: "frame", mair: "mair" }),
      artifacts: [unchanged, { ...unchanged, machine: "mair", ...change }],
    });
    assert.match(result.posted[0], /Incomplete comparison/);
    assert.match(result.posted[0], /Missing comparison: mair/);
    assert.equal(result.candidate, undefined);
  }
});

test("ambiguous or unrelated PR associations cannot receive the report", async (t) => {
  for (const associatedPulls of [
    [],
    [scheduled, { ...scheduled, number: 2 }],
    [{ ...scheduled, head: { ...scheduled.head, repo: { id: 2 } } }],
    [{ ...scheduled, head: { ...scheduled.head, ref: "other" } }],
  ]) {
    const result = await run(t, { associated: false, associatedPulls });
    assert.deepEqual(result.posted, []);
    assert.equal(result.candidate, undefined);
    assert.ok(result.warning);
  }
});

test("a partial publication leaves the previous report visible and skips auto-merge", async (t) => {
  const result = { posted: [], minimized: [] };
  const minor = {
    ...unchanged,
    classification: "minor",
    output: "x".repeat(70000),
  };
  await assert.rejects(
    run(t, { artifacts: [minor], failPart: 2, result }),
    /publication failed/,
  );
  assert.equal(result.posted.length, 1);
  assert.deepEqual(result.minimized, []);
  assert.equal(result.autoMerge, undefined);
});

test("artifacts for another run and invalid or missing input leave the PR untouched", async (t) => {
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
    [{ ...unchanged, base: null }],
    [{ ...unchanged, head: "stale" }],
    [{ ...unchanged, merge: null }],
    [{ ...unchanged, classification: "unknown" }],
    [{ ...unchanged, classification: "major" }],
    [{ ...unchanged, error: "unexpected failure" }],
    [unchanged, unchanged],
    [unchanged, { ...unchanged, machine: "other" }],
  ]) {
    const result = await run(t, { artifacts });
    assert.ok(result.warning);
    if (artifacts.length === 1) {
      assert.deepEqual(result.posted, []);
    } else {
      assert.match(result.posted[0], /Incomplete comparison/);
    }
    assert.equal(result.autoMerge, undefined);
  }
});

test("a failed re-upload cannot reuse an earlier comparison for that job", async (t) => {
  const jobs = [
    { name: "frame", run_attempt: 2 },
    { name: "mair", run_attempt: 1 },
    { name: "frame", run_attempt: 1 },
  ];
  const matrix = JSON.stringify({ frame: "frame", mair: "mair" });
  const artifacts = [unchanged, { ...unchanged, machine: "mair" }];
  const stale = await run(t, { jobs, matrix, artifacts });
  assert.match(stale.posted[0], /Missing comparison: frame/);
  assert.equal(stale.autoMerge, undefined);

  artifacts[0] = { ...unchanged, attempt: 2 };
  const fresh = await run(t, { jobs, matrix, artifacts });
  assert.equal(fresh.autoMerge, "pr");
});

test("a missing host leaves valid comparisons visible without allowing merge", async (t) => {
  const result = await run(t, {
    matrix: JSON.stringify({ frame: "frame", mair: "mair" }),
  });
  assert.match(result.posted[0], /Missing comparison: mair/);
  assert.match(result.posted[0], /No changes[\s\S]*frame/);
  assert.equal(result.autoMerge, undefined);
});

test("diff failures are visible and block auto-merge", async (t) => {
  const error = {
    ...unchanged,
    classification: "error",
    error: "timeout",
    output: "partial comparison",
  };
  const result = await run(t, { artifacts: [error] });
  assert.match(
    result.posted[0],
    /### Major changes[\s\S]*failed: timeout[\s\S]*partial comparison/,
  );
  assert.equal(result.autoMerge, undefined);
});

test("a new head or merge revision after publication blocks auto-merge", async (t) => {
  for (const change of [
    { head: { ...scheduled.head, sha: "newer" } },
    { merge_commit_sha: "rebased" },
  ]) {
    const result = await run(t, {
      afterPublication: { ...scheduled, ...change },
    });
    assert.equal(result.posted.length, 1);
    assert.equal(result.autoMerge, undefined);
  }
});
