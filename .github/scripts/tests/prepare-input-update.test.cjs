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
    error = "patch conflict",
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
  const after = { ...before, [updatedPin]: { narHash: changed ? "new" : "old" } };
  await fs.writeFile(
    path.join(temp, "pins.lock.before.json"),
    JSON.stringify(before),
  );
  await fs.writeFile(
    path.join(root, ".tack/pins.lock.json"),
    JSON.stringify(after),
  );
  await fs.writeFile(
    path.join(temp, "tack-update.json"),
    JSON.stringify({
      kind: "tack-update",
      pins: [
        { name: updatedPin, status: "updated", error: null },
        { name: "bad", status: "failed", error },
      ],
    }),
  );
  const outputs = {};
  const options = {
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
      async getExecOutput() {
        return { stdout: files.join("\0") + "\0" };
      },
      async exec(command, args) {
        if (args.includes(".#update-schemas")) {
          return refreshSchemas(root);
        }

        await fs.writeFile(
          path.join(temp, "flake-update-body.md"),
          `Automated update of flake inputs.\n\n${updatedPin}: old → new\n`,
        );
      },
    },
  };
  return {
    options,
    outputs,
    body: () => fs.readFile(path.join(temp, "flake-update-body.md"), "utf8"),
  };
}

async function writeSchemas(root, schemas) {
  for (const [file, schema] of Object.entries(schemas)) {
    const target = path.join(root, "nixos/_mixins", file);
    await fs.mkdir(path.dirname(target), { recursive: true });
    await fs.writeFile(target, JSON.stringify(schema));
  }
}

test("a partial nixpkgs update reports only changed schemas and their version bumps", async (t) => {
  const { options, outputs, body } = await fixture(t, {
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
  execFileSync("git", ["init", "-q"], { cwd: options.root });
  execFileSync("git", ["add", "nixos"], { cwd: options.root });
  options.exec.getExecOutput = async (command, args, settings) => ({
    stdout: execFileSync(command, args, { ...settings, encoding: "utf8" }),
  });

  await prepare(options);
  assert.deepEqual(outputs["add-paths"].split("\n"), [
    ":(literal).tack/pins.lock.json",
    ":(literal)nixos/_mixins/bazarr/schema.json",
    ":(literal)nixos/_mixins/seerr/schema/settings.json",
    ":(literal)nixos/_mixins/servarr/schema/sonarr.json",
  ]);
  assert.ok(
    (await body()).includes(
      "**Updated settings schemas**\n\n- Bazarr 1.6.2 → 1.6.3\n- Seerr\n- Sonarr\n\n",
    ),
  );
});

test("a nixpkgs bump without schema changes omits the section", async (t) => {
  const { options, body } = await fixture(t, {
    updatedPin: "nixpkgs",
    refreshSchemas() {},
  });
  options.outcome = "success";
  await prepare(options);
  assert.doesNotMatch(await body(), /Updated settings schemas/);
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

test("partial updates can be published with failed inputs named and rejected patches excluded", async (t) => {
  const { options, outputs, body } = await fixture(t, {
    files: [
      ".tack/pins.lock.json",
      ".tack/patches/bad.patch.rej",
      ".tack/diffs/good.diff",
    ],
  });
  await prepare(options);
  assert.equal(outputs.publish, true);
  assert.deepEqual(outputs["add-paths"].split("\n"), [
    ":(literal).tack/pins.lock.json",
    ":(literal).tack/diffs/good.diff",
  ]);
  assert.match(await body(), /good: old → new/);
  assert.ok(
    (await body()).includes("`bad` stayed pinned.\n\n```\npatch conflict\n```"),
  );
  assert.match(
    await body(),
    /https:\/\/github.com\/example\/nix\/actions\/runs\/123/,
  );
});

test("partial update diagnostics keep hunk numbers and backticks literal", async (t) => {
  const error = "error applying hunk #1\nrun `tack update --refresh-patches bad`";
  const { options, body } = await fixture(t, { error });
  await prepare(options);
  assert.ok(
    (await body()).includes(`\`bad\` stayed pinned.\n\n\`\`\`\n${error}\n\`\`\``),
  );
});

test("embedded fences cannot end a PR diagnostic", async (t) => {
  const error = "patch failed\n`````\n#1 [unexpected link](https://example.org)\n```";
  const { options, body } = await fixture(t, { error });
  await prepare(options);
  const fence = (await body()).match(/^`{6,}$/m)?.[0];
  assert.ok(fence);
  assert.ok(
    (await body()).includes(`\`bad\` stayed pinned.\n\n${fence}\n${error}\n${fence}`),
  );
  assert.match(await body(), /\n\n\[Failed update run\]/);
});

test("failure without any updated pins does not publish even if tack wrote reject files", async (t) => {
  const { options, outputs } = await fixture(t, {
    changed: false,
    files: [".tack/patches/bad.patch.rej"],
  });
  await prepare(options);
  assert.deepEqual(outputs, { publish: false });
});

test("successful updates publish the regular body", async (t) => {
  const { options, outputs, body } = await fixture(t);
  options.outcome = "success";
  await prepare(options);
  assert.equal(outputs.publish, true);
  assert.doesNotMatch(await body(), /failed|stayed pinned/);
});

test("an unchanged successful update still lets the PR action reconcile its branch", async (t) => {
  const { options, outputs } = await fixture(t, { changed: false, files: [] });
  options.outcome = "success";
  await prepare(options);
  assert.equal(outputs.publish, true);
  assert.equal(outputs["add-paths"], ":(literal).tack/pins.lock.json");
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

test("an invalid report fails preparation without publishing", async (t) => {
  const { options, outputs } = await fixture(t);
  await fs.writeFile(
    path.join(options.temp, "tack-update.json"),
    JSON.stringify({ kind: "tack-update", pins: [{}] }),
  );
  await assert.rejects(prepare(options), /Invalid tack update report/);
  assert.equal(outputs.publish, undefined);
});
