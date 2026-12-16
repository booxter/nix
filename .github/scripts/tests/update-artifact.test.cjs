"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { pack, unpack } = require("../update-artifact.cjs");

async function fixture(t, app = "flake", target = "inputs") {
  const temp = await fs.mkdtemp(path.join(os.tmpdir(), "update-"));
  t.after(() => fs.rm(temp, { recursive: true, force: true }));
  const prepared = path.join(temp, "prepared");
  const root = path.join(temp, "checkout");
  await fs.mkdir(prepared);
  await fs.mkdir(root);
  const env = {
    GITHUB_SHA: "base",
    GITHUB_EVENT_NAME: "schedule",
    GITHUB_RUN_ID: "100",
    GITHUB_RUN_ATTEMPT: "2",
    UPDATE_APP: app,
    TARGET: target,
    PREPARE_ATTEMPT: "2",
    UPDATE_TITLE: "update",
    RUNNER_TEMP: temp,
    SUMMARY: path.join(temp, "summary.md"),
  };
  const outputs = {};
  const core = {
    setOutput(name, value) {
      outputs[name] = value;
    },
  };
  const artifact = path.join(prepared, "update.json");
  return {
    env,
    root,
    outputs,
    artifact,
    async publish() {
      await unpack({ core, env, root });
    },
    async original(name) {
      const destination = path.join(root, name);
      await fs.mkdir(path.dirname(destination), { recursive: true });
      await fs.writeFile(destination, "original");
    },
    async bundle(files) {
      await fs.writeFile(env.SUMMARY, "update summary");
      for (const [name, content] of Object.entries(files)) {
        const source = path.join(temp, "source", name);
        await fs.mkdir(path.dirname(source), { recursive: true });
        await fs.writeFile(source, content);
      }
      await pack(
        {
          ...env,
          RUNNER_TEMP: prepared,
          UPDATE_FILES: JSON.stringify(Object.keys(files)),
        },
        path.join(temp, "source"),
      );
    },
  };
}

test("a fresh publisher restores pins, regenerated schemas and PR text", async (t) => {
  const f = await fixture(t);
  const files = {
    ".tack/pins.lock.json": '{"nixpkgs":{}}',
    "nixos/_mixins/bazarr/schema.json": '{"version":"1.6.3"}',
    "nixos/_mixins/servarr/schema/sonarr.json": "{}",
  };
  for (const name of Object.keys(files)) {
    await f.original(name);
  }
  await f.bundle(files);
  await f.publish();
  for (const [file, text] of Object.entries(files)) {
    assert.equal(await fs.readFile(path.join(f.root, file), "utf8"), text);
  }
  assert.equal(
    await fs.readFile(path.join(f.env.RUNNER_TEMP, "body.md"), "utf8"),
    "<!-- scheduled-flake-update -->\nupdate summary",
  );
  assert.equal(f.outputs["add-paths"].split("\n").length, 3);
});

test("the publisher enforces the original target even after preparation", async (t) => {
  const f = await fixture(t, "update-rust-crates", "fleet-tools");
  await f.original("apps/fleet-tools/Cargo.lock");
  await f.bundle({ "apps/fleet-tools/Cargo.lock": "version = 4\n" });
  await f.publish();
  assert.equal(
    await fs.readFile(path.join(f.root, "apps/fleet-tools/Cargo.lock"), "utf8"),
    "version = 4\n",
  );
  f.env.TARGET = "kanidm-tools";
  await assert.rejects(f.publish(), /identity/);
});

test("out-of-scope changes reject the entire update before files are written", async (t) => {
  const f = await fixture(t);
  await f.bundle({
    ".tack/pins.lock.json": "{}",
    ".github/workflows/ci.yml": "unexpected",
  });
  await assert.rejects(f.publish(), /Unexpected update path/);
  assert.deepEqual(await fs.readdir(f.root), []);
  assert.deepEqual(f.outputs, {});
});

test("stale, misdirected and malformed bundles never reach publication", async (t) => {
  const file = ".tack/pins.lock.json";
  for (const change of [
    { run: "99" },
    { attempt: "1" },
    { sha: "older" },
    { body: "" },
    { files: {} },
    { files: { [file]: null } },
    { files: { [file]: "broken JSON" } },
    { files: { ".tack/patches/../../bad.patch": "bad" } },
    { files: { "nixos/_mixins/unknown/schema.json": "{}" } },
  ]) {
    const f = await fixture(t);
    await f.original(file);
    await f.bundle({ [file]: "{}" });
    const update = JSON.parse(await fs.readFile(f.artifact, "utf8"));
    await fs.writeFile(f.artifact, JSON.stringify({ ...update, ...change }));
    await assert.rejects(f.publish());
    assert.equal(
      await fs.readFile(path.join(f.root, file), "utf8"),
      "original",
    );
    assert.deepEqual(f.outputs, {});
  }
});

test("a retried publisher uses the original preparation and trusted branch", async (t) => {
  const f = await fixture(t);
  await f.original(".tack/pins.lock.json");
  await f.bundle({ ".tack/pins.lock.json": "{}" });
  f.env.GITHUB_RUN_ATTEMPT = "3";
  await f.publish();
  assert.equal(f.outputs.branch, "ci/flake-update");
});

test("the publisher rejects a symlinked destination before writing any files", async (t) => {
  const f = await fixture(t);
  await f.original(".tack/pins.lock.json");
  await fs.symlink(f.env.RUNNER_TEMP, path.join(f.root, ".tack", "patches"));
  await f.bundle({
    ".tack/pins.lock.json": "{}",
    ".tack/patches/input.patch": "change",
  });
  await assert.rejects(f.publish(), /Unsafe update destination/);
  assert.equal(
    await fs.readFile(path.join(f.root, ".tack/pins.lock.json"), "utf8"),
    "original",
  );
});
