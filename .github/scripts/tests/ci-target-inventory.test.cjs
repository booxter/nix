"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const {
  toBuildMatrixEntries,
  toCheckBatchMatrixEntries,
  toNixosTestMatrixEntries,
} = require("../ci-target-inventory.cjs");

test("only the first full system build for each host produces a config diff", () => {
  const system = "nixosConfigurations.frame.config.system.build.toplevel";
  const attrs = [
    "nixosConfigurations.frame.config.boot.kernelPackages.kernel",
    system,
    system,
    "darwinConfigurations.mair.system",
  ];
  const targets = attrs.map((attr) => ({ attr, name: attr, runner: "runner" }));
  const entries = toBuildMatrixEntries(targets);

  assert.deepEqual(entries.map((entry) => entry.diff_machine), ["", "frame", "", "mair"]);
  assert.deepEqual(entries.map((entry) => entry.diff_order), ["", "001", "", "003"]);
});

test("checks use their platform's runner, including VM tests on their own", () => {
  const checks = {
    "aarch64-darwin": { batch: ["formatter"], nixosTests: [] },
    "x86_64-linux": { batch: [], nixosTests: ["boot", "network"] },
  };

  assert.deepEqual(toCheckBatchMatrixEntries(checks), [{
    cmd: 'nix run .#ci-build -- ".#checks.aarch64-darwin.formatter"',
    name: "Other checks (aarch64-darwin)",
    os: "nix-ci-darwin",
  }]);
  assert.deepEqual(
    toNixosTestMatrixEntries(checks).map(({ name, os }) => [name, os]),
    [["boot (x86_64-linux)", "nix-ci"], ["network (x86_64-linux)", "nix-ci"]],
  );
});
