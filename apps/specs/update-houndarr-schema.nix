{ pkgs, ... }:
{
  package = (import ../settings-schemas.nix { inherit pkgs; }).houndarr.update;
  description = "Refresh Houndarr settings from the packaged instance models.";
}
