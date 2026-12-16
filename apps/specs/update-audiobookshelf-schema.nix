{ pkgs, ... }:
{
  package = (import ../settings-schemas.nix { inherit pkgs; }).audiobookshelf.update;
  description = "Refresh Audiobookshelf settings from the packaged server and OpenAPI document.";
}
