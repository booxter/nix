{ pkgs, ... }:
{
  package = (import ../settings-schemas.nix { inherit pkgs; }).aurral.update;
  description = "Refresh Aurral settings from the pinned server and Lidarr plugin.";
}
