"use strict";

const fs = require("node:fs/promises");
const path = require("node:path");

const { pack } = require("./update-artifact.cjs");
const { schemaPaths } = require("./update-paths.cjs");

module.exports = async function prepare({
  exec,
  core,
  context,
  root = process.cwd(),
  temp = process.env.RUNNER_TEMP,
  outcome = process.env.UPDATE_OUTCOME,
}) {
  const before = path.join(temp, "pins.lock.before.json");
  const after = path.join(root, ".tack/pins.lock.json");
  const oldLock = JSON.parse(await fs.readFile(before, "utf8"));
  const newLock = JSON.parse(await fs.readFile(after, "utf8"));

  // Tack retains failed pins and saves the others before returning failure.
  if (
    outcome === "failure" &&
    JSON.stringify(oldLock) === JSON.stringify(newLock)
  ) {
    core.setOutput("publish", false);
    return;
  }

  const refresh = ["nixpkgs", "nixpkgs-unstable"].some(
    (name) => oldLock[name]?.narHash !== newLock[name]?.narHash,
  );
  if (refresh) {
    await exec.exec("nix", ["run", ".#update-schemas"], { cwd: root });
  }

  const { stdout } = await exec.getExecOutput(
    "git",
    [
      "ls-files",
      "--modified",
      "--deleted",
      "--others",
      "--exclude-standard",
      "-z",
      "--",
      ".tack/default.nix",
      ".tack/diffs",
      ".tack/patches",
      ".tack/pins.lock.json",
      ...(refresh ? schemaPaths : []),
    ],
    { cwd: root },
  );
  const files = [
    ...new Set(
      stdout.split("\0").filter((file) => file && !file.endsWith(".rej")),
    ),
  ];
  if (!files.length) {
    // Let create-pull-request reconcile an existing update PR after a no-op success.
    files.push(".tack/pins.lock.json");
  }

  const summary = path.join(temp, "flake-update-body.md");
  const changes = files
    .filter((file) => schemaPaths.includes(file))
    .flatMap((file) => ["--schema", file]);
  if (outcome === "failure") {
    changes.push(
      "--tack-report",
      path.join(temp, "tack-update.json"),
      "--run-url",
      `${context.serverUrl}/${context.repo.owner}/${context.repo.repo}/actions/runs/${context.runId}`,
    );
  }
  await exec.exec(
    "nix",
    [
      "run",
      ".#flake-input-update-summary",
      "--",
      before,
      after,
      "--trigger",
      context.eventName,
      ...changes,
      "--output",
      summary,
    ],
    { cwd: root },
  );

  await pack(
    files,
    summary,
    {
      ...process.env,
      RUNNER_TEMP: temp,
      UPDATE_APP: "flake",
      TARGET: "inputs",
    },
    root,
  );
  core.setOutput("publish", true);
};
