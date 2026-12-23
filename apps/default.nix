{
  autoUpgradeEvaluation,
  fleetInventory,
  inputs,
  maintenancePlanner,
  outputs,
  pkgs,
  system,
}:
let
  inherit (pkgs) lib;
  commonArgs = {
    inherit
      autoUpgradeEvaluation
      fleetInventory
      inputs
      outputs
      pkgs
      system
      ;
  };
  specPaths =
    lib.mapAttrs'
      (fileName: _: lib.nameValuePair (lib.removeSuffix ".nix" fileName) (./specs + "/${fileName}"))
      (
        lib.filterAttrs (fileName: type: type == "regular" && lib.hasSuffix ".nix" fileName) (
          builtins.readDir ./specs
        )
      );
  declarations =
    lib.mapAttrs (_: path: import path commonArgs) specPaths
    // (import ./settings-schemas.nix { inherit pkgs; }).apps
    // (import ./maintenance.nix {
      inherit
        fleetInventory
        maintenancePlanner
        outputs
        pkgs
        ;
    });
  appSpecs = lib.mapAttrs (
    name: declaration:
    let
      fields = builtins.attrNames declaration;
    in
    assert lib.assertMsg (builtins.isAttrs declaration) "app spec ${name} must return an attribute set";
    assert lib.assertMsg (
      fields == [
        "description"
        "package"
      ]
    ) "app spec ${name} must return exactly description and package";
    assert lib.assertMsg (lib.isDerivation declaration.package)
      "app spec ${name} package must be a derivation";
    assert lib.assertMsg (builtins.isString declaration.description)
      "app spec ${name} description must be a string";
    declaration // { program = "${declaration.package}/bin/${name}"; }
  ) declarations;
  mkApp = _name: appSpec: {
    type = "app";
    inherit (appSpec) program;
    meta.description = appSpec.description;
  };
in
{
  apps = pkgs.lib.mapAttrs mkApp appSpecs;
  packages = pkgs.lib.mapAttrs (_: appSpec: appSpec.package) appSpecs;
}
