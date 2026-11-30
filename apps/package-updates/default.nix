{ pkgs }:
let
  packageUpdateTools = import ./package.nix { inherit pkgs; };
in
{
  packages = {
    plan-package-updates = packageUpdateTools;
    update-packages = packageUpdateTools;
    update-oci-images = packageUpdateTools;
    update-go-modules = packageUpdateTools;
    update-rust-crates = packageUpdateTools;
  };
}
