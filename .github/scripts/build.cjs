"use strict";

async function build(exec, input, link) {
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
  const options = link ? ["--out-link", link] : [];
  await exec.exec("nix", ["run", ".#ci-build", "--", ...options, ...targets]);
}

module.exports = { build };
