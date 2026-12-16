"use strict";

// Run with TACK_BIN pointing to the pinned tack used by `nix run .#tack`.
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const prepare = require("../prepare-input-update.cjs");

function command(cwd, executable, args) {
  const result = spawnSync(executable, args, { cwd, encoding: "utf8" });
  if (result.error) {
    throw result.error;
  }
  assert.equal(
    result.status,
    0,
    `${executable}: ${result.stdout}\n${result.stderr}`,
  );
  return result.stdout.trim();
}

function commit(root) {
  command(root, "git", ["add", "."]);
  command(root, "git", [
    "-c",
    "commit.gpgSign=false",
    "-c",
    "user.name=Fixture",
    "-c",
    "user.email=fixture@example.org",
    "commit",
    "-qm",
    "fixture",
  ]);
  return command(root, "git", ["rev-parse", "HEAD"]);
}

test("real tack keeps a conflicting pin while publishing the other input's update", async (t) => {
  assert.ok(process.env.TACK_BIN, "Set TACK_BIN to the pinned tack executable");
  const scratch = await fs.mkdtemp(path.join(os.tmpdir(), "tack-partial-"));
  t.after(() => fs.rm(scratch, { recursive: true, force: true }));
  const root = path.join(scratch, "consumer");
  const temp = path.join(scratch, "temp");
  await fs.mkdir(root);
  await fs.mkdir(temp);
  command(root, "git", ["init", "-qb", "main"]);
  const tack = (...args) => command(root, process.env.TACK_BIN, args);
  tack("init");

  const upstreams = {};
  for (const name of ["good", "bad"]) {
    const upstream = path.join(scratch, name);
    await fs.mkdir(upstream);
    command(upstream, "git", ["init", "-qb", "main"]);
    await fs.writeFile(path.join(upstream, "value"), "original\n");
    const rev = commit(upstream);
    upstreams[name] = { path: upstream, rev };
    tack("add", name, `git+file://${upstream}?ref=main`, "--fetch");
  }
  const patch = path.join(scratch, "change.patch");
  await fs.writeFile(
    patch,
    "diff --git a/value b/value\n--- a/value\n+++ b/value\n@@ -1 +1 @@\n-original\n+patched\n",
  );
  tack("patch", "add", "bad", patch);
  commit(root);
  const lockPath = path.join(root, ".tack/pins.lock.json");
  const oldLock = JSON.parse(await fs.readFile(lockPath, "utf8"));
  await fs.copyFile(lockPath, path.join(temp, "pins.lock.before.json"));

  for (const upstream of Object.values(upstreams)) {
    await fs.writeFile(path.join(upstream.path, "value"), "upstream update\n");
    upstream.rev = commit(upstream.path);
  }

  const reportPath = path.join(temp, "tack-update.json");
  const result = spawnSync(
    process.env.TACK_BIN,
    ["update", "--json-report", reportPath],
    {
      cwd: root,
      encoding: "utf8",
    },
  );
  assert.equal(result.status, 1, result.stderr);
  const report = JSON.parse(await fs.readFile(reportPath, "utf8"));
  assert.equal(report.pins.find((pin) => pin.name === "bad").status, "failed");
  const newLock = JSON.parse(await fs.readFile(lockPath, "utf8"));
  assert.equal(newLock.good.rev, upstreams.good.rev);
  assert.deepEqual(newLock.bad, oldLock.bad);

  const outputs = {};
  await prepare({
    root,
    temp,
    outcome: "failure",
    context: {
      eventName: "schedule",
      serverUrl: "https://github.com",
      repo: { owner: "example", repo: "nix" },
      runId: 123,
    },
    core: {
      setOutput(name, value) {
        outputs[name] = value;
      },
    },
    exec: {
      async getExecOutput(executable, args) {
        return { stdout: command(root, executable, args) };
      },
      async exec() {
        await fs.writeFile(
          path.join(temp, "flake-update-body.md"),
          "Successful update of good.\n",
        );
      },
    },
  });
  assert.equal(outputs.publish, true);
  const body = await fs.readFile(
    path.join(temp, "flake-update-body.md"),
    "utf8",
  );
  assert.match(body, /Successful update of good/);
  assert.match(body, /`bad` stayed pinned/);
  command(root, "git", [
    "--literal-pathspecs",
    "add",
    "--",
    ...JSON.parse(outputs.files),
  ]);
  const proposedFiles = command(root, "git", [
    "diff",
    "--cached",
    "--name-only",
  ]);
  assert.match(proposedFiles, /\.tack\/pins.lock.json/);
  assert.doesNotMatch(proposedFiles, /\.rej/);
  assert.match(
    command(root, "git", ["ls-files", "--others", "--exclude-standard"]),
    /\.rej/,
  );
});
