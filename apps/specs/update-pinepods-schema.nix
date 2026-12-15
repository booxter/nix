{ pkgs, ... }:
let
  schema = pkgs.callPackage ../../nixos/_mixins/pinepods/schema.nix { };
in
{
  package = pkgs.writeShellApplication {
    name = "update-pinepods-schema";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.git
    ];
    text = ''
      install -m 0644 ${schema} "$(git rev-parse --show-toplevel)/nixos/_mixins/pinepods/schema.json"
    '';
  };
  description = "Refresh PinePods models from the OpenAPI document for the pinned image.";
}
