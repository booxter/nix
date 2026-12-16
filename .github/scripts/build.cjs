"use strict";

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

module.exports = { build };
