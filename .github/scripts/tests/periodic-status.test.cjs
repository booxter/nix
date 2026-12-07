"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const report = require("../periodic-status.cjs");

function run(number, conclusion, fields = {}) {
  return {
    id: number,
    event: "schedule",
    name: "Package updates",
    workflow_id: 7,
    run_number: number,
    run_attempt: 1,
    html_url: `https://github.com/example/nix/actions/runs/${number}`,
    conclusion,
    ...fields,
  };
}

function failedJob(name, step, id = 1) {
  return {
    id,
    name,
    html_url: `https://example.org/jobs/${id}`,
    conclusion: "failure",
    steps: [{ name: step, conclusion: "failure" }],
  };
}

class Repository {
  runs = [];
  jobs = [];
  issues = [];
  updateReport = null;

  async deliver(trigger) {
    const paginate = async (endpoint, params) => endpoint(params);
    paginate.iterator = async function* (endpoint, params) {
      yield { data: await endpoint(params) };
    };
    const actions = {
      listWorkflowRuns: ({ workflow_id, event }) =>
        this.runs.filter(
          (run) => run.workflow_id === workflow_id && run.event === event,
        ),
      listJobsForWorkflowRun: ({ run_id }) =>
        this.jobs.filter((job) => job.run_id === run_id),
    };
    const issues = {
      listForRepo: ({ state }) =>
        this.issues.filter((issue) => issue.state === state),
      create: (fields) =>
        this.issues.push({
          number: this.issues.length + 1,
          state: "open",
          ...fields,
        }),
      update: ({ issue_number, ...fields }) =>
        Object.assign(this.issues[issue_number - 1], fields),
    };
    await report({
      github: { paginate, rest: { actions, issues } },
      context: {
        repo: { owner: "example", repo: "nix" },
        payload: { workflow_run: trigger },
      },
      core: { warning() {} },
      readReport: async () => {
        if (!this.updateReport) {
          throw new Error("Report missing");
        }
        return this.updateReport;
      },
    });
  }

  async finish(result, jobs = []) {
    this.runs.unshift(result);
    this.jobs.push(...jobs.map((job) => ({ ...job, run_id: result.id })));
    await this.deliver(result);
  }
}

test("matrix failures share one owner-assigned issue until the schedule recovers", async () => {
  const repo = new Repository();
  await repo.finish(run(1, "failure"), [
    failedJob("Package source (nico)", "Update package sources"),
    failedJob("OCI image tag (seerr)", "Update OCI image tags", 2),
  ]);
  const [issue] = repo.issues;
  assert.deepEqual(issue.assignees, ["example"]);
  assert.match(issue.title, /Package updates/);
  assert.match(issue.body, /Package source \(nico\)/);
  assert.match(issue.body, /Update OCI image tags/);

  await repo.finish(run(2, "failure"), [
    failedJob("Plan update targets", "Plan targets"),
  ]);
  assert.equal(repo.issues.length, 1);
  assert.match(issue.body, /First failure: .*runs\/1\/attempts\/1/);
  assert.match(issue.body, /Latest failure: .*runs\/2\/attempts\/1/);
  assert.match(issue.body, /Plan targets/);
  assert.doesNotMatch(issue.body, /nico/);

  await repo.finish(run(3, "success", { event: "workflow_dispatch" }));
  await repo.finish(run(4, "success", { workflow_id: 8 }));
  await repo.finish(run(5, "cancelled"));
  assert.equal(issue.state, "open");

  await repo.finish(run(6, "success"));
  await repo.deliver(run(2, "failure"));
  assert.equal(issue.state, "closed");
  assert.match(issue.body, /Recovered in .*runs\/6\/attempts\/1/);
  assert.equal(repo.issues.length, 1);

  await repo.finish(run(7, "timed_out"));
  await repo.deliver(run(6, "success"));
  assert.equal(repo.issues.length, 2);
  assert.equal(repo.issues[1].state, "open");
  assert.match(repo.issues[1].body, /First failure: .*runs\/7\/attempts\/1/);
});

test("a tack patch conflict keeps hunk numbers and commands literal", async () => {
  const repo = new Repository();
  const url = "https://github.com/SaumonNet/proxmox-nixos/pull/284";
  const error = `apply ${url}: flake.lock: error applying hunk #1, run \`tack update --refresh-patches proxmox-nixos\``;
  repo.updateReport = {
    kind: "tack-update",
    pins: [{ name: "proxmox-nixos", status: "failed", error }],
  };
  await repo.finish(run(1, "failure"), [
    failedJob("update", "Update flake inputs"),
  ]);
  assert.ok(
    repo.issues[0].body.includes(`\`proxmox-nixos\`:\n\n\`\`\`\n${error}\n\`\`\``),
  );
});

test("embedded fences cannot end an issue diagnostic", async () => {
  const repo = new Repository();
  const error = "patch failed\n```\n#1 [unexpected link](https://example.org)\n```";
  repo.updateReport = {
    kind: "tack-update",
    pins: [{ name: "bad", status: "failed", error }],
  };
  await repo.finish(run(1, "failure"), [
    failedJob("update", "Update flake inputs"),
  ]);
  const fence = repo.issues[0].body.match(/^`{4,}$/m)?.[0];
  assert.ok(fence);
  assert.ok(
    repo.issues[0].body.includes(`\`bad\`:\n\n${fence}\n${error}\n${fence}`),
  );
});

test("a missing report still leaves a link to the failed step's job", async () => {
  const repo = new Repository();
  const job = failedJob("update", "Update flake inputs");
  await repo.finish(run(1, "failure"), [job]);
  assert.ok(repo.issues[0].body.includes(job.html_url));
  assert.match(repo.issues[0].body, /Update flake inputs/);
});

test("a delayed event cannot replace a rerun's report with its older artifact", async () => {
  const repo = new Repository();
  const first = {
    kind: "tack-update",
    pins: [{ name: "old", status: "failed", error: "old failure" }],
  };
  repo.updateReport = first;
  await repo.finish(run(1, "failure"), [
    failedJob("update", "Update flake inputs"),
  ]);
  repo.updateReport = {
    kind: "tack-update",
    pins: [{ name: "new", status: "failed", error: "new failure" }],
  };
  await repo.finish(run(1, "failure", { run_attempt: 2 }));
  const latestBody = repo.issues[0].body;
  assert.match(latestBody, /new failure/);
  repo.updateReport = first;
  await repo.deliver(run(1, "failure"));
  assert.equal(repo.issues[0].body, latestBody);
});
