{ pkgs, ... }:
{
  package = (import ../settings-schemas.nix { inherit pkgs; }).shelfmark.update;
  description = "Regenerate Shelfmark's settings schema from the packaged source.";
}
