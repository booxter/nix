{ pkgs, ... }:
let
  schemas = pkgs.callPackage ../../nixos/_mixins/servarr/schema { };
in
{
  package = pkgs.writeShellApplication {
    name = "update-servarr-schemas";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.git
    ];
    text = ''
      install -m 0644 ${schemas}/*.json "$(git rev-parse --show-toplevel)/nixos/_mixins/servarr/schema/"
    '';
  };
  description = "Refresh Servarr settings schemas from the packaged sources.";
}
