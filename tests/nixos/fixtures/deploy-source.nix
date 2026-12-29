{
  pkgs,
  flake,
  paths,
}:
pkgs.linkFarm "deploy-source" {
  ".tack/default.nix" = pkgs.writeText "deploy-tack.nix" "{ _patched = {}; }";
  "flake.nix" = flake;
  "paths.json" = paths;
}
