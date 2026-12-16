{ pkgs, ... }:
{
  package = (import ../settings-schemas.nix { inherit pkgs; }).bazarr.update;
  description = "Refresh Bazarr settings from the packaged validators.";
}
