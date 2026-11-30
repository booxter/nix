"use strict";

const { Buffer } = require("node:buffer");

const failures = new Set([
  "failure",
  "timed_out",
  "startup_failure",
  "action_required",
  "stale",
]);
const latestHeading = "\n\nLatest failure: ";

function runLink(run) {
  return `[#${run.run_number}, attempt ${run.run_attempt}](${run.html_url}/attempts/${run.run_attempt})`;
}

async function latestScheduledResult(github, repo, workflowId) {
  const pages = github.paginate.iterator(github.rest.actions.listWorkflowRuns, {
    ...repo,
    workflow_id: workflowId,
    event: "schedule",
    status: "completed",
    per_page: 30,
  });
  for await (const { data } of pages) {
    const run = data.find(
      (item) => item.conclusion === "success" || failures.has(item.conclusion),
    );
    if (run) {
      return run;
    }
  }
}

async function openReport(github, repo, marker) {
  const pages = github.paginate.iterator(github.rest.issues.listForRepo, {
    ...repo,
    creator: "github-actions[bot]",
    state: "open",
    per_page: 100,
  });
  for await (const { data } of pages) {
    const issue = data.find(
      (item) => !item.pull_request && item.body?.startsWith(marker),
    );
    if (issue) {
      return issue;
    }
  }
}

async function tackConflicts(github, repo, job, core) {
  // Quote only the pin, upstream patch URL and rejected file from tack's diagnostic.
  const pattern =
    /^\S+ ([\w.-]+): FAILED: apply (https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+), [^\n]*?\.rej: ([\w./-]+): error applying hunk/gm;
  try {
    const { data } = await github.rest.actions.downloadJobLogsForWorkflowRun({
      ...repo,
      job_id: job.id,
    });
    return Array.from(
      Buffer.from(data).toString().matchAll(pattern),
      ([, pin, url, file]) =>
        `  - \`${pin}\`: [patch](${url}) failed to apply to \`${file}\`.`,
    );
  } catch (error) {
    core.warning(
      `Could not read tack diagnostics for job ${job.id}: ${error.message}`,
    );
    return [];
  }
}

async function failedJobs(github, repo, run, core) {
  const jobs = await github.paginate(
    github.rest.actions.listJobsForWorkflowRun,
    {
      ...repo,
      run_id: run.id,
      per_page: 100,
    },
  );
  const lines = [];
  for (const job of jobs.filter((job) => failures.has(job.conclusion))) {
    const steps = (job.steps || [])
      .filter((step) => failures.has(step.conclusion))
      .map((step) => step.name);
    lines.push(
      `- [${job.name}](${job.html_url})`,
      ...steps.map((step) => `  - ${step}`),
    );
    if (steps.includes("Update flake inputs")) {
      lines.push(...(await tackConflicts(github, repo, job, core)));
    }
  }
  return lines.join("\n");
}

module.exports = async function report({ github, context, core }) {
  const trigger = context.payload.workflow_run;
  if (
    trigger.event !== "schedule" ||
    (trigger.conclusion !== "success" && !failures.has(trigger.conclusion))
  ) {
    return;
  }

  // Completion events can arrive out of order, including reruns of older schedules.
  const repo = context.repo;
  const run = await latestScheduledResult(github, repo, trigger.workflow_id);
  if (!run) {
    return;
  }
  const marker = `<!-- periodic-workflow:${run.workflow_id} -->`;
  const issue = await openReport(github, repo, marker);
  const issues = github.rest.issues;
  if (run.conclusion === "success") {
    if (issue) {
      await issues.update({
        ...repo,
        issue_number: issue.number,
        body: `${issue.body}\n\nRecovered in ${runLink(run)}.`,
        state: "closed",
        state_reason: "completed",
      });
    }
    return;
  }

  const first = issue
    ? issue.body.split(latestHeading)[0]
    : `${marker}\n\nFirst failure: ${runLink(run)}`;
  const details = await failedJobs(github, repo, run, core);
  const body =
    `${first}${latestHeading}${runLink(run)} (${run.conclusion})\n\n${details}`.trimEnd();
  if (!issue) {
    await issues.create({
      ...repo,
      title: `Scheduled workflow failed: ${run.name}`,
      body,
      assignees: [repo.owner],
    });
  } else if (issue.body !== body) {
    await issues.update({ ...repo, issue_number: issue.number, body });
  }
};
