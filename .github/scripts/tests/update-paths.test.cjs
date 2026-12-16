"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { allowedPaths, checkPackagePaths } = require("../update-paths.cjs");

const root = path.resolve(__dirname, "../../..");

test("each scheduled target has its own existing update files", () => {
  const seen = new Set();
  const images = Object.keys(
    require("../../../apps/package-updates/oci-targets.json"),
  );
  const inventories = [
    ["update-packages", "targets"],
    ["update-go-modules", "go-targets"],
    ["update-rust-crates", "rust-targets"],
  ];
  const jobs = inventories.flatMap(([app, inventory]) => {
    const { targets } = require(
      `../../../apps/package-updates/${inventory}.json`,
    );
    return targets.map(({ attr }) => [app, attr]);
  });
  for (const [app, target] of [
    ...jobs,
    ...images.map((image) => ["update-oci-images", image]),
  ]) {
    for (const file of allowedPaths(app, target)) {
      assert.ok(fs.lstatSync(path.join(root, file)).isFile(), file);
      assert.ok(!seen.has(file), file);
      seen.add(file);
    }
  }
});

test("updates reject unknown targets and unrelated changes", async () => {
  assert.throws(() => allowedPaths("update-packages", "../unknown"), /Unknown/);
  assert.throws(() => allowedPaths("update-rust-crates", "repairr"), /Unknown/);
  const env = { UPDATE_APP: "update-go-modules", TARGET: "repairr" };
  for (const file of [
    "pkgs/media-repair/main.go",
    "apps/fleet-tools/Cargo.lock",
    ".github/workflows/auto-update.yml",
  ]) {
    const exec = { getExecOutput: async () => ({ stdout: file + "\0" }) };
    await assert.rejects(checkPackagePaths({ exec, env }), /Unexpected change/);
  }
});
