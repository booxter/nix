"use strict";

const fs = require("node:fs/promises");
const path = require("node:path");
const {
  allowedPaths,
  schemaPaths,
  checkPackagePaths,
} = require("./update-paths.cjs");

const prefixes = new Map([
  ["update-packages", "ci/package-update-"],
  ["update-oci-images", "ci/oci-image-update-"],
  ["update-go-modules", "ci/go-module-update-"],
  ["update-rust-crates", "ci/rust-crate-update-"],
]);

function updateBranch(app, target) {
  return app === "flake"
    ? "ci/flake-update"
    : prefixes.get(app) + target.replace(/[^A-Za-z0-9._-]/g, "-");
}

// An unchanged checkout still needs publication to reconcile a stale PR.
async function hasOpenUpdate(github, context, app, target) {
  const { data } = await github.rest.pulls.list({
    ...context.repo,
    head: `${context.repo.owner}:${updateBranch(app, target)}`,
    base: context.payload.repository.default_branch,
    state: "open",
    per_page: 1,
  });
  return data.length > 0;
}

// The caller's matrix and the bundle both come from preparation jobs.
// Check their destination against the publisher's own trusted inventory.
function publicationScope(env) {
  const { UPDATE_APP: app, TARGET: target } = env;
  const flake = app === "flake" && target === "inputs";
  const paths = flake ? null : allowedPaths(app, target);
  if (!env.UPDATE_TITLE || /[\r\n\0]/.test(env.UPDATE_TITLE)) {
    throw new Error("Invalid update destination");
  }
  return { paths, branch: updateBranch(app, target) };
}

async function preparePackage({
  exec,
  github,
  context,
  core,
  env = process.env,
  root = process.cwd(),
}) {
  const { allowed, changed } = await checkPackagePaths({ exec, env, root });
  if (
    !changed &&
    !(await hasOpenUpdate(github, context, env.UPDATE_APP, env.TARGET))
  ) {
    core.setOutput("publish", false);
    return;
  }
  await pack(allowed, env.SUMMARY, env, root);
  core.setOutput("publish", true);
}

async function pack(paths, summary, env = process.env, root = process.cwd()) {
  const files = {};
  for (const file of paths) {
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
  const body = await fs.readFile(summary, "utf8");
  const update = {
    app: env.UPDATE_APP,
    target: env.TARGET,
    sha: env.GITHUB_SHA,
    run: env.GITHUB_RUN_ID,
    attempt: env.GITHUB_RUN_ATTEMPT,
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
    schemaPaths.includes(file)
  );
}

async function checkDestination(root, name) {
  let current = root;
  for (const component of name.split("/")) {
    current = path.join(current, component);
    try {
      const stat = await fs.lstat(current);
      const final = current === path.join(root, name);
      if (final ? !stat.isFile() : !stat.isDirectory()) {
        throw new Error(`Unsafe update destination: ${name}`);
      }
    } catch (error) {
      if (error.code === "ENOENT" && tackPatch(name)) {
        return;
      }
      throw error;
    }
  }
}

function validateBundle(update, env) {
  if (
    !update ||
    update.run !== env.GITHUB_RUN_ID ||
    update.attempt !== env.PREPARE_ATTEMPT ||
    update.sha !== env.GITHUB_SHA ||
    update.app !== env.UPDATE_APP ||
    update.target !== env.TARGET
  ) {
    throw new Error("Unexpected update identity");
  }

  const { paths: allowed, branch } = publicationScope(env);
  if (
    !update.files ||
    typeof update.files !== "object" ||
    Array.isArray(update.files) ||
    typeof update.body !== "string" ||
    !update.body.trim() ||
    update.body.includes("\0")
  ) {
    throw new Error("Incomplete update");
  }
  const entries = Object.entries(update.files);
  if (
    !entries.length ||
    allowed?.some((file) => !Object.hasOwn(update.files, file))
  ) {
    throw new Error("Missing update files");
  }
  for (const [name, content] of entries) {
    if (!(allowed ? allowed.includes(name) : flakeFile(name))) {
      throw new Error(`Unexpected update path: ${name}`);
    }
    if (content === null && tackPatch(name)) {
      continue;
    }
    if (typeof content !== "string" || content.includes("\0")) {
      throw new Error(`Invalid file contents: ${name}`);
    }
    if (name.endsWith(".json")) {
      JSON.parse(content);
    }
  }
  return { entries, branch };
}

async function unpack({ core, env = process.env, root = process.cwd() }) {
  const file = path.join(env.RUNNER_TEMP, "prepared", "update.json");
  if (!(await fs.lstat(file)).isFile()) {
    throw new Error("Expected a regular update artifact");
  }
  const update = JSON.parse(await fs.readFile(file, "utf8"));
  const { entries, branch } = validateBundle(update, env);
  for (const [name] of entries) {
    await checkDestination(root, name);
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
  const marker =
    env.UPDATE_APP === "flake"
      ? `<!-- ${env.GITHUB_EVENT_NAME === "schedule" ? "scheduled" : "manual"}-flake-update -->\n`
      : "";
  await fs.writeFile(
    path.join(env.RUNNER_TEMP, "body.md"),
    marker + update.body,
  );
  core.setOutput("branch", branch);
  core.setOutput(
    "add-paths",
    entries.map(([name]) => `:(literal)${name}`).join("\n"),
  );
}

module.exports = { preparePackage, hasOpenUpdate, pack, unpack };
