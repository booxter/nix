"use strict";

const fs = require("node:fs/promises");
const path = require("node:path");
const failedInputs = require("./tack-report.cjs");

const { pack } = require("./update-artifact.cjs");
const { schemaPaths } = require("./update-paths.cjs");

async function schemaVersion(root, file) {
  const schema = JSON.parse(await fs.readFile(path.join(root, file), "utf8"));
  const version =
    schema.version ?? schema.info?.version ?? schema["x-shelfmark-version"];
  return version == null ? null : String(version);
}

function serviceName(file) {
  const mixin = file.split("/")[2];
  const name = mixin === "servarr" ? path.basename(file, ".json") : mixin;
  if (name === "pinepods") {
    return "PinePods";
  }
  return name[0].toUpperCase() + name.slice(1);
}

async function schemaChanges(root, files, previousVersions) {
  const changes = [];
  for (const file of files) {
    if (!file.startsWith("nixos/_mixins/")) {
      continue;
    }

    const before = previousVersions.get(file);
    const after = await schemaVersion(root, file);
    changes.push({ name: serviceName(file), before, after });
  }
  return changes;
}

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

  const previousVersions = new Map();
  const refreshed = [];
  if (
    ["nixpkgs", "nixpkgs-unstable"].some(
      (name) => oldLock[name]?.narHash !== newLock[name]?.narHash,
    )
  ) {
    for (const file of schemaPaths) {
      previousVersions.set(file, await schemaVersion(root, file));
    }

    await exec.exec("nix", ["run", ".#update-schemas"], { cwd: root });
    refreshed.push(...schemaPaths);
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
      ...refreshed,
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

  const details = path.join(temp, "details.json");
  const failures =
    outcome === "failure"
      ? failedInputs(
          JSON.parse(
            await fs.readFile(path.join(temp, "tack-update.json"), "utf8"),
          ),
        )
      : [];
  await fs.writeFile(
    details,
    JSON.stringify({
      schemas: await schemaChanges(root, files, previousVersions),
      failures,
      run: `${context.serverUrl}/${context.repo.owner}/${context.repo.repo}/actions/runs/${context.runId}`,
    }),
  );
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
      "--details",
      details,
      "--output",
      path.join(temp, "flake-update-body.md"),
    ],
    { cwd: root },
  );

  await pack(
    files,
    path.join(temp, "flake-update-body.md"),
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
