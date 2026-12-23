{
  fleetInventory,
  inputs,
  outputs,
  system,
}:
let
  nixpkgsInput = inputs.nixpkgs;
  inherit (nixpkgsInput) lib;
  plainPkgs = nixpkgsInput.legacyPackages.${system};
  pkgs = import nixpkgsInput {
    inherit system;
    config.allowUnfree = true;
    overlays = [
      outputs.overlays.additions
      outputs.overlays.modifications
    ];
  };
  maintenancePlanner = pkgs.callPackage ./pkgs/maintenance-planner {
    atomicFileWrites = pkgs.atomic-file-writes;
    maintenanceInput = import ./per-system/checks/maintenance-input.nix { inherit lib pkgs; };
  };
  autoUpgradeEvaluation = import ./lib/auto-upgrade/evaluate.nix {
    inherit
      fleetInventory
      lib
      outputs
      ;
  };
  appSet = import ./apps {
    inherit
      maintenancePlanner
      autoUpgradeEvaluation
      fleetInventory
      inputs
      outputs
      pkgs
      system
      ;
  };
  commonArgs = {
    inherit
      maintenancePlanner
      appSet
      autoUpgradeEvaluation
      fleetInventory
      inputs
      lib
      outputs
      pkgs
      plainPkgs
      system
      ;
  };
  modulePaths =
    lib.mapAttrs'
      (fileName: _: lib.nameValuePair (lib.removeSuffix ".nix" fileName) (./per-system + "/${fileName}"))
      (
        lib.filterAttrs (fileName: type: type == "regular" && lib.hasSuffix ".nix" fileName) (
          builtins.readDir ./per-system
        )
      );
in
lib.mapAttrs (_: path: import path commonArgs) modulePaths
