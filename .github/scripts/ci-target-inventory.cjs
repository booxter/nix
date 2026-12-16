"use strict";

function checkRunner(system) {
  const runners = {
    "aarch64-darwin": "nix-ci-darwin",
    "x86_64-linux": "nix-ci",
  };
  const runner = runners[system];
  if (!runner) {
    throw new Error(`No check runner configured for ${system}`);
  }
  return runner;
}

function hostTargetForAttr(attr) {
  const match = attr.match(/^(nixos|darwin)Configurations\.([^.]+)\./);
  return match ? { platform: match[1], host: match[2] } : null;
}

function diffMachineForAttr(attr) {
  const target = hostTargetForAttr(attr);
  if (!target) {
    return null;
  }
  const expected =
    target.platform === "nixos"
      ? `nixosConfigurations.${target.host}.config.system.build.toplevel`
      : `darwinConfigurations.${target.host}.system`;
  return attr === expected ? target.host : null;
}

function toBuildMatrixEntries(targets) {
  const seen = new Set();

  return targets.map((target) => {
    const machine = diffMachineForAttr(target.attr);
    const shouldDiff = machine && !seen.has(machine);

    if (shouldDiff) {
      seen.add(machine);
    }

    return {
      name: target.name,
      targets: [`.#${target.attr}`],
      diff_machine: shouldDiff ? machine : "",
      os: target.runner,
    };
  });
}

function toCheckBatchMatrixEntries(checksBySystem) {
  return Object.entries(checksBySystem).flatMap(([system, groups]) => {
    if (groups.batch.length === 0) {
      return [];
    }
    return [
      {
        targets: groups.batch.map((name) => `.#checks.${system}.${name}`),
        name: `Other checks (${system})`,
        os: checkRunner(system),
      },
    ];
  });
}

function toNixosTestMatrixEntries(checksBySystem) {
  return Object.entries(checksBySystem).flatMap(([system, groups]) =>
    groups.nixosTests.map((check) => ({
      targets: [`.#checks.${system}.${check}`],
      name: `${check} (${system})`,
      os: checkRunner(system),
    })),
  );
}

function setMatrices(core, inventory) {
  const { buildTargets, checks } = JSON.parse(inventory);
  const matrices = {
    build_matrix: toBuildMatrixEntries(buildTargets),
    check_batch_matrix: toCheckBatchMatrixEntries(checks),
    nixos_test_matrix: toNixosTestMatrixEntries(checks),
  };
  for (const [name, include] of Object.entries(matrices)) {
    core.setOutput(name, JSON.stringify({ include }));
  }
}

async function build(exec, input) {
  const targets = JSON.parse(input);
  if (
    !Array.isArray(targets) ||
    !targets.length ||
    targets.some(
      (target) => typeof target !== "string" || !target.startsWith(".#"),
    )
  ) {
    throw new Error("Expected local flake targets");
  }
  await exec.exec("nix", ["run", ".#ci-build", "--", ...targets]);
}

function setBuildMatrix(core, targets) {
  const include = toBuildMatrixEntries(JSON.parse(targets));
  core.setOutput("build_matrix", JSON.stringify({ include }));
}

module.exports = { setMatrices, setBuildMatrix, build };
