"use strict";

const fs = require("node:fs/promises");
const path = require("node:path");
const failedInputs = require("./tack-report.cjs");
const codeBlock = require("./markdown.cjs");

const schemaGlobs = [
  "nixos/_mixins/*/schema.json",
  "nixos/_mixins/*/schema/*.json",
];

async function schemaVersion(root, file) {
  const schema = JSON.parse(await fs.readFile(path.join(root, file), "utf8"));
  return schema.version ?? schema.info?.version ?? schema["x-shelfmark-version"];
}

function serviceName(file) {
  const mixin = file.split("/")[2];
  const name = mixin === "servarr" ? path.basename(file, ".json") : mixin;
  if (name === "pinepods") {
    return "PinePods";
  }
  return name[0].toUpperCase() + name.slice(1);
}

async function appendSchemaChanges(body, root, files, previousVersions) {
  const changes = [];
  for (const file of files) {
    if (!file.startsWith("nixos/_mixins/")) {
      continue;
    }

    const before = previousVersions.get(file);
    const after = await schemaVersion(root, file);
    const version =
      before && after && before !== after ? ` ${before} → ${after}` : "";
    changes.push(`- ${serviceName(file)}${version}`);
  }

  if (changes.length) {
    await fs.appendFile(
      body,
      `\n**Updated settings schemas**\n\n${changes.join("\n")}\n`,
    );
  }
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
  const schemaPaths = [];
  if (
    ["nixpkgs", "nixpkgs-unstable"].some(
      (name) => oldLock[name]?.narHash !== newLock[name]?.narHash,
    )
  ) {
    for await (const file of fs.glob(schemaGlobs, { cwd: root })) {
      previousVersions.set(file, await schemaVersion(root, file));
    }

    await exec.exec("nix", ["run", ".#update-schemas"], { cwd: root });
    schemaPaths.push(...schemaGlobs.map((glob) => `:(glob)${glob}`));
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
      ...schemaPaths,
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

  const body = path.join(temp, "flake-update-body.md");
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
      "--output",
      body,
    ],
    { cwd: root },
  );

  await appendSchemaChanges(body, root, files, previousVersions);

  if (outcome === "failure") {
    const report = JSON.parse(
      await fs.readFile(path.join(temp, "tack-update.json"), "utf8"),
    );
    const failures = failedInputs(report).map(
      ({ name, error }) => `\`${name}\` stayed pinned.\n\n${codeBlock(error)}\n`,
    );
    const runUrl = `${context.serverUrl}/${context.repo.owner}/${context.repo.repo}/actions/runs/${context.runId}`;
    await fs.appendFile(
      body,
      [
        "",
        "Some inputs failed to update. Successful updates are included above.",
        "",
        ...failures,
        "",
        `[Failed update run](${runUrl}).`,
        "",
      ].join("\n"),
    );
  }

  // Literal pathspecs keep Git from treating filenames as patterns.
  core.setOutput(
    "add-paths",
    files.map((file) => `:(literal)${file}`).join("\n"),
  );
  core.setOutput("publish", true);
};
