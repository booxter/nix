"use strict";

const fs = require("node:fs/promises");
const path = require("node:path");
const { allowedPaths } = require("./update-paths.cjs");

// The two preparation jobs already select literal Git pathspecs. Transfer only
// those files, including a null entry for a removed Tack patch.
async function pack(env = process.env, root = process.cwd()) {
  const files = {};
  for (const spec of env.ADD_PATHS.split("\n")) {
    if (!spec.startsWith(":(literal)")) {
      throw new Error("Expected literal update paths");
    }
    const file = spec.slice(":(literal)".length);
    const source = path.join(root, file);
    try {
      if (!(await fs.lstat(source)).isFile()) {
        throw new Error(`Not a regular file: ${file}`);
      }
      files[file] = await fs.readFile(source, "utf8");
    } catch (error) {
      if (error.code !== "ENOENT") {
        throw error;
      }
      files[file] = null;
    }
  }
  const body = await fs.readFile(env.SUMMARY, "utf8");
  const update = {
    app: env.UPDATE_APP,
    target: env.TARGET,
    sha: env.GITHUB_SHA,
    body,
    files,
  };
  await fs.writeFile(
    path.join(env.RUNNER_TEMP, "update.json"),
    JSON.stringify(update),
  );
}

function tackPatch(file) {
  return /^\.tack\/(diffs|patches)\/(?:[\w-]+\/)*[\w.-]+\.(patch|diff)$/.test(
    file,
  );
}

function flakeFile(file) {
  return (
    file === ".tack/pins.lock.json" ||
    file === ".tack/default.nix" ||
    tackPatch(file) ||
    /^nixos\/_mixins\/[\w-]+\/schema(?:\/[\w-]+)?\.json$/.test(file)
  );
}

async function unpack({ core, env = process.env, root = process.cwd() }) {
  const file = path.join(env.RUNNER_TEMP, "prepared", "update.json");
  const update = JSON.parse(await fs.readFile(file, "utf8"));
  if (
    update.sha !== env.GITHUB_SHA ||
    update.app !== env.UPDATE_APP ||
    update.target !== env.TARGET
  ) {
    throw new Error("Unexpected update identity");
  }

  const allowed =
    update.app === "flake" ? null : allowedPaths(update.app, update.target);
  const entries = Object.entries(update.files);
  if (!entries.length || typeof update.body !== "string") {
    throw new Error("Incomplete update");
  }
  for (const [name, content] of entries) {
    if (!(allowed ? allowed.includes(name) : flakeFile(name))) {
      throw new Error(`Unexpected update path: ${name}`);
    }
    if (typeof content !== "string" && !(content === null && tackPatch(name))) {
      throw new Error(`Invalid file contents: ${name}`);
    }
  }

  for (const [name, content] of entries) {
    const destination = path.join(root, name);
    if (content === null) {
      await fs.unlink(destination);
    } else {
      await fs.mkdir(path.dirname(destination), { recursive: true });
      await fs.writeFile(destination, content);
    }
  }
  await fs.writeFile(path.join(env.RUNNER_TEMP, "body.md"), update.body);
  core.setOutput(
    "add-paths",
    entries.map(([name]) => `:(literal)${name}`).join("\n"),
  );
}

module.exports = { pack, unpack };
