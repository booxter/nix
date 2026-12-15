{ pkgs, ... }:
let
  schema = pkgs.callPackage ../../nixos/_mixins/audiobookshelf/schema { };
in
{
  package = pkgs.writeShellApplication {
    name = "update-audiobookshelf-schema";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.git
    ];
    text = ''
      install -m 0644 ${schema} "$(git rev-parse --show-toplevel)/nixos/_mixins/audiobookshelf/schema.json"
    '';
  };
  description = "Refresh Audiobookshelf settings from the packaged server and OpenAPI document.";
}
