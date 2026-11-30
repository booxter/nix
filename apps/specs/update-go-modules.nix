{ pkgs, ... }:
{
  package = (import ../package-updates { inherit pkgs; }).packages.update-go-modules;
  description = "Update an in-tree Go module and its Nix vendor hash.";
}
