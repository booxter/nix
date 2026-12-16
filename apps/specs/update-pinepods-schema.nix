{ pkgs, ... }:
{
  package = (import ../settings-schemas.nix { inherit pkgs; }).pinepods.update;
  description = "Refresh PinePods models from the OpenAPI document for the pinned image.";
}
