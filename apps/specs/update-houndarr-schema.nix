{ pkgs, ... }:
let
  schema = pkgs.callPackage ../../nixos/_mixins/houndarr/schema.nix { };
in
{
  package = pkgs.writeShellApplication {
    name = "update-houndarr-schema";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.git
    ];
    text = ''
      install -m 0644 ${schema} "$(git rev-parse --show-toplevel)/nixos/_mixins/houndarr/schema.json"
    '';
  };
  description = "Refresh Houndarr settings from the packaged instance models.";
}
