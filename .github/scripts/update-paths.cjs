"use strict";

const packages = require("../../apps/package-updates/targets.json");
const go = require("../../apps/package-updates/go-targets.json");
const rust = require("../../apps/package-updates/rust-targets.json");

const schemas = require("../../apps/settings-schemas.json");
const schemaPaths = Object.values(schemas).flatMap(({ files }) => files);
const images = require("../../apps/package-updates/oci-targets.json");

function allowedPaths(app, target) {
  const matches = (entry) => entry.attr === target;
  if (app === "update-packages") {
    const pkg = packages.targets.find(matches);
    if (pkg?.files?.length) {
      return pkg.files;
    }
  }
  if (app === "update-oci-images" && Object.hasOwn(images, target)) {
    const { path, schema } = images[target];
    return schema ? [path, ...schemas[schema].files] : [path];
  }
  if (app === "update-go-modules") {
    const mod = go.targets.find(matches);
    if (mod) {
      return ["go.mod", "go.sum", mod.hash_file ?? "default.nix"].map(
        (file) => `${mod.directory}/${file}`,
      );
    }
  }
  if (app === "update-rust-crates") {
    const crate = rust.targets.find(matches);
    if (crate) {
      return [`${crate.directory}/Cargo.lock`];
    }
  }
  throw new Error(`Unknown update target: ${app} ${target}`);
}

async function checkPackagePaths({ exec, core, env = process.env }) {
  const allowed = allowedPaths(env.UPDATE_APP, env.TARGET);
  const commands = [
    ["diff", "--name-only", "--no-renames", "-z", "HEAD"],
    ["ls-files", "--others", "--exclude-standard", "-z"],
  ];
  for (const args of commands) {
    const { stdout } = await exec.getExecOutput("git", args, { silent: true });
    for (const file of stdout.split("\0").filter(Boolean)) {
      if (!allowed.includes(file)) {
        throw new Error(`Unexpected change for ${env.TARGET}: ${file}`);
      }
    }
  }

  core.setOutput("files", JSON.stringify(allowed));
}

module.exports = { allowedPaths, checkPackagePaths, schemaPaths };
