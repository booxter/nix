{ pkgs, ... }:
let
  schema = pkgs.callPackage ../../nixos/_mixins/seerr/schema { };
in
{
  package = pkgs.writeShellApplication {
    name = "update-seerr-schema";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.git
    ];
    text = ''
      install -m 0644 ${schema} "$(git rev-parse --show-toplevel)/nixos/_mixins/seerr/schema/settings.json"
    '';
  };
  description = "Refresh Seerr settings from the packaged server.";
}
