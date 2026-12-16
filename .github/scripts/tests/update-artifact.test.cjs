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
    UPDATE_APP: app,
    TARGET: target,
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
    async bundle(files) {
      await fs.writeFile(env.SUMMARY, "update summary");
      for (const [name, content] of Object.entries(files)) {
        const source = path.join(temp, "source", name);
        await fs.mkdir(path.dirname(source), { recursive: true });
        await fs.writeFile(source, content);
      }
      const paths = Object.keys(files)
        .map((name) => ":(literal)" + name)
        .join("\n");
      await pack(
        { ...env, RUNNER_TEMP: prepared, ADD_PATHS: paths },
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
  await f.bundle(files);
  await f.publish();
  for (const [file, text] of Object.entries(files)) {
    assert.equal(await fs.readFile(path.join(f.root, file), "utf8"), text);
  }
  assert.equal(
    await fs.readFile(path.join(f.env.RUNNER_TEMP, "body.md"), "utf8"),
    "update summary",
  );
  assert.equal(f.outputs["add-paths"].split("\n").length, 3);
});

test("the publisher enforces the original target even after preparation", async (t) => {
  const f = await fixture(t, "update-rust-crates", "fleet-tools");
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
