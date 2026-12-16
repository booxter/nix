"use strict";

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const prepare = require("../prepare-input-update.cjs");

async function fixture(
  t,
  {
    changed = true,
    files = [".tack/pins.lock.json"],
    updatedPin = "good",
    refreshSchemas = () => assert.fail("unexpected schema refresh"),
  } = {},
) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "input-update-"));
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  const temp = path.join(root, "temp");
  await fs.mkdir(temp);
  await fs.mkdir(path.join(root, ".tack"));
  const before = { [updatedPin]: { narHash: "old" }, bad: { rev: "old" } };
  const after = {
    ...before,
    [updatedPin]: { narHash: changed ? "new" : "old" },
  };
  await fs.writeFile(
    path.join(temp, "pins.lock.before.json"),
    JSON.stringify(before),
  );
  await fs.writeFile(
    path.join(root, ".tack/pins.lock.json"),
    JSON.stringify(after),
  );
  const outputs = {};
  const options = {
    root,
    temp,
    outcome: "failure",
    context: {
      payload: { repository: { default_branch: "master" } },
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
      async getExecOutput() {
        return { stdout: files.join("\0") + "\0" };
      },
      async exec(command, args) {
        if (args.includes(".#update-schemas")) {
          return refreshSchemas(root);
        }
        await fs.writeFile(path.join(temp, "flake-update-body.md"), "summary");
      },
    },
  };
  return {
    options,
    outputs,
  };
}

async function bundledFiles({ temp }) {
  const update = JSON.parse(
    await fs.readFile(path.join(temp, "update.json"), "utf8"),
  );
  return Object.keys(update.files);
}

async function writeSchemas(root, schemas) {
  for (const [file, schema] of Object.entries(schemas)) {
    const target = path.join(root, "nixos/_mixins", file);
    await fs.mkdir(path.dirname(target), { recursive: true });
    await fs.writeFile(target, JSON.stringify(schema));
  }
}

test("a partial nixpkgs update bundles only changed schemas", async (t) => {
  const { options } = await fixture(t, {
    updatedPin: "nixpkgs",
    refreshSchemas(root) {
      return writeSchemas(root, {
        "bazarr/schema.json": { version: "1.6.3" },
        "seerr/schema/settings.json": { type: "object" },
        "seerr/resources.json": {},
        "servarr/schema/sonarr.json": { version: "5", definitions: {} },
      });
    },
  });
  await writeSchemas(options.root, {
    "bazarr/schema.json": { version: "1.6.2" },
    "jellyfin/schema/settings.json": {},
    "seerr/schema/settings.json": {},
    "servarr/schema/sonarr.json": { version: "5" },
  });
  const git = (...args) => execFileSync("git", args, { cwd: options.root });
  git("init", "-q");
  await fs.mkdir(path.join(options.root, ".tack/diffs"));
  await fs.writeFile(path.join(options.root, ".tack/diffs/old.diff"), "patch");
  git("add", "nixos", ".tack/diffs");
  git(
    "-c",
    "user.name=Fixture",
    "-c",
    "user.email=fixture@example.org",
    "commit",
    "--no-gpg-sign",
    "-qm",
    "baseline",
  );
  git("mv", ".tack/diffs/old.diff", ".tack/diffs/new name.diff");
  options.exec.getExecOutput = async (command, args, settings) => ({
    stdout: execFileSync(command, args, { ...settings, encoding: "utf8" }),
  });

  await prepare(options);
  assert.deepEqual(await bundledFiles(options), [
    ".tack/diffs/new name.diff",
    ".tack/diffs/old.diff",
    ".tack/pins.lock.json",
    "nixos/_mixins/bazarr/schema.json",
    "nixos/_mixins/seerr/schema/settings.json",
    "nixos/_mixins/servarr/schema/sonarr.json",
  ]);
});

test("failed schema generation blocks publication", async (t) => {
  const { options, outputs } = await fixture(t, {
    updatedPin: "nixpkgs-unstable",
    refreshSchemas() {
      throw new Error("schema generation failed");
    },
  });
  options.outcome = "success";
  await assert.rejects(prepare(options), /schema generation failed/);
  assert.equal(outputs.publish, undefined);
});

test("partial updates exclude rejected patches", async (t) => {
  const { options, outputs } = await fixture(t, {
    files: [
      ".tack/pins.lock.json",
      ".tack/patches/bad.patch.rej",
      ".tack/diffs/good.diff",
    ],
  });
  await prepare(options);
  assert.equal(outputs.publish, true);
  assert.deepEqual(await bundledFiles(options), [
    ".tack/diffs/good.diff",
    ".tack/pins.lock.json",
  ]);
});

test("failure without any updated pins does not publish even if tack wrote reject files", async (t) => {
  const { options, outputs } = await fixture(t, {
    changed: false,
    files: [".tack/patches/bad.patch.rej"],
  });
  await prepare(options);
  assert.deepEqual(outputs, { publish: false });
});

test("an unchanged successful update skips publication without a PR", async (t) => {
  const { options, outputs } = await fixture(t, { changed: false, files: [] });
  options.outcome = "success";
  options.github = { rest: { pulls: { list: async () => ({ data: [] }) } } };
  await prepare(options);
  assert.equal(outputs.publish, false);
  await assert.rejects(bundledFiles(options), { code: "ENOENT" });
});

test("an unchanged successful update still lets the PR action reconcile its branch", async (t) => {
  const { options, outputs } = await fixture(t, { changed: false, files: [] });
  options.outcome = "success";
  options.github = {
    rest: {
      pulls: {
        list: async ({ head }) => ({
          data: head === "example:ci/flake-update" ? [{ number: 1 }] : [],
        }),
      },
    },
  };
  await prepare(options);
  assert.equal(outputs.publish, true);
  assert.deepEqual(await bundledFiles(options), [".tack/pins.lock.json"]);
});

test("a broken summary fails preparation and never enables publication", async (t) => {
  const { options, outputs } = await fixture(t);
  options.exec.exec = async () => {
    throw new Error("summary failed");
  };
  await assert.rejects(prepare(options), /summary failed/);
  assert.equal(outputs.publish, undefined);
});

test("an invalid lock fails preparation without publishing", async (t) => {
  const { options, outputs } = await fixture(t);
  await fs.writeFile(
    path.join(options.root, ".tack/pins.lock.json"),
    "invalid lock",
  );
  await assert.rejects(prepare(options), SyntaxError);
  assert.equal(outputs.publish, undefined);
});
