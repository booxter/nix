{ pkgs, ... }:
let
  schema = pkgs.callPackage ../../nixos/_mixins/jellyfin/schema { };
in
{
  package = pkgs.writeShellApplication {
    name = "update-jellyfin-schema";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.git
    ];
    text = ''
      install -m 0644 ${schema} "$(git rev-parse --show-toplevel)/nixos/_mixins/jellyfin/schema/settings.json"
    '';
  };
  description = "Regenerate settings from the packaged Jellyfin version's OpenAPI specification.";
}
