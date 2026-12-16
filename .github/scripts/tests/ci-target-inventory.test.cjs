"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { setMatrices, build } = require("../ci-target-inventory.cjs");

function matrices(buildTargets, checks) {
  const output = {};
  const core = {
    setOutput(name, value) {
      output[name] = JSON.parse(value).include;
    },
  };
  setMatrices(core, JSON.stringify({ buildTargets, checks }));
  return output;
}

test("only the first full system build for each host produces a config diff", () => {
  const system = "nixosConfigurations.frame.config.system.build.toplevel";
  const attrs = [
    "nixosConfigurations.frame.config.boot.kernelPackages.kernel",
    system,
    system,
    "darwinConfigurations.mair.system",
  ];
  const targets = attrs.map((attr) => ({ attr, name: attr, runner: "runner" }));
  const entries = matrices(targets, {}).build_matrix;

  assert.deepEqual(
    entries.flatMap((entry) => entry.targets),
    attrs.map((attr) => `.#${attr}`),
  );
  assert.deepEqual(
    entries.map((entry) => entry.diff_machine),
    ["", "frame", "", "mair"],
  );
});

test("checks use their platform's runner, including VM tests on their own", () => {
  const checks = {
    "aarch64-darwin": { batch: ["formatter"], nixosTests: [] },
    "x86_64-linux": { batch: [], nixosTests: ["boot", "network"] },
  };

  const { check_batch_matrix, nixos_test_matrix } = matrices([], checks);
  assert.deepEqual(
    check_batch_matrix.map(({ name, os }) => ({ name, os })),
    [
      {
        name: "Other checks (aarch64-darwin)",
        os: "nix-ci-darwin",
      },
    ],
  );
  assert.deepEqual(
    nixos_test_matrix.map(({ name, os }) => [name, os]),
    [
      ["boot (x86_64-linux)", "nix-ci"],
      ["network (x86_64-linux)", "nix-ci"],
    ],
  );
});

test("builds reject options and non-local installables", async () => {
  for (const value of [[], ["--impure"], ["github:example/repo"], "command"]) {
    await assert.rejects(
      build({}, JSON.stringify(value)),
      /local flake targets/,
    );
  }
});
