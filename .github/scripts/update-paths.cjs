"use strict";

const packages = require("../../apps/package-updates/targets.json");
const go = require("../../apps/package-updates/go-targets.json");
const rust = require("../../apps/package-updates/rust-targets.json");

function packagePaths(target) {
  const plugin = "jellyfin-plugin-";
  if (target.startsWith(plugin)) {
    const dir =
      "nixos/beast/pkgs/jellyfin-plugins/" + target.slice(plugin.length);
    return [`${dir}/package.nix`, `${dir}/deps.json`];
  }

  switch (target) {
    case "ebook-converter-cli":
      return ["nixos/_mixins/shelfmark/ebook-converter/cli/default.nix"];
    case "ismc":
      return ["darwin/_mixins/thermal-accounting/pkgs/ismc/default.nix"];
    case "nico-cli":
      return ["hm/_mixins/dev/nvidia/pkgs/nico-cli/default.nix"];
    case "opentelemetry-dotnet-instrumentation":
      return [`pkgs/${target}/default.nix`, `pkgs/${target}/deps.json`];
    case "paperless-llm-ocr":
    case "prometheus-paperless-exporter":
      return [`nixos/_mixins/paperless/pkgs/${target}/default.nix`];
    case "pinepods-yt-dlp":
      return ["nixos/_mixins/pinepods/yt-dlp.nix"];
    case "ts-json-schema-generator":
      return ["nixos/_mixins/seerr/schema/generator.nix"];
    default:
      return [`pkgs/${target}/default.nix`];
  }
}

const imagePaths = new Map([
  [
    "pinepods",
    [
      "nixos/_mixins/pinepods/image-pin.nix",
      "nixos/_mixins/pinepods/schema.json",
    ],
  ],
  ["pinepods-ai", ["nixos/_mixins/pinepods/ai-image-pin.nix"]],
  ["watchstate", ["nixos/_mixins/watchstate/image-pin.nix"]],
]);

function allowedPaths(app, target) {
  const matches = (entry) => entry.attr === target;
  if (app === "update-packages" && packages.targets.some(matches)) {
    return packagePaths(target);
  }
  if (app === "update-oci-images" && imagePaths.has(target)) {
    return imagePaths.get(target);
  }
  const module = (app === "update-go-modules" ? go : rust).targets.find(
    matches,
  );
  if (module && app === "update-go-modules") {
    const hash =
      target === "grafana-dashboards" ? "package.nix" : "default.nix";
    return ["go.mod", "go.sum", hash].map(
      (file) => `${module.directory}/${file}`,
    );
  }
  if (module && app === "update-rust-crates") {
    return [`${module.directory}/Cargo.lock`];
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

  core.setOutput(
    "add-paths",
    allowed.map((file) => `:(literal)${file}`).join("\n"),
  );
}

module.exports = { allowedPaths, checkPackagePaths };
