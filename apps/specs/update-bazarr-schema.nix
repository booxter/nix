{ pkgs, ... }:
let
  schema = pkgs.callPackage ../../nixos/_mixins/bazarr/schema.nix { };
in
{
  package = pkgs.writeShellApplication {
    name = "update-bazarr-schema";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.git
    ];
    text = ''
      install -m 0644 ${schema} "$(git rev-parse --show-toplevel)/nixos/_mixins/bazarr/schema.json"
    '';
  };
  description = "Refresh Bazarr settings from the packaged validators.";
}
