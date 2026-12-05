{ pkgs, ... }:
let
  schema = pkgs.callPackage ../../nixos/_mixins/shelfmark/schema.nix { };
in
{
  package = pkgs.writeShellApplication {
    name = "update-shelfmark-schema";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.git
    ];
    text = ''
      install -m 0644 ${schema}/schema.json \
        "$(git rev-parse --show-toplevel)/nixos/_mixins/shelfmark/schema.json"
    '';
  };
  description = "Regenerate Shelfmark's settings schema from the packaged source.";
}
