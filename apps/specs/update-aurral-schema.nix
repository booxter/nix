{ pkgs, ... }:
let
  schema = pkgs.callPackage ../../nixos/_mixins/aurral/schema.nix { };
in
{
  package = pkgs.writeShellApplication {
    name = "update-aurral-schema";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.git
    ];
    text = ''
      install -m 0644 ${schema} "$(git rev-parse --show-toplevel)/nixos/_mixins/aurral/schema.json"
    '';
  };
  description = "Refresh Aurral settings from the pinned server and Lidarr plugin.";
}
