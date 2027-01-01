{
  config,
  inputs,
  lib,
  modulesPath,
  pkgs,
  ...
}:
let
  nativeUtils = import (modulesPath + "/../lib/utils.nix") {
    inherit config lib pkgs;
  };
  native = nativeUtils.systemdUtils.lib;
  systemdLib = import (inputs.systemd-nix + "/lib") { inherit lib; };
  convert =
    package:
    let
      version = lib.toInt (lib.versions.major package.version);
    in
    if builtins.elem version systemdLib.supportedVersions then
      import ./renderer.nix {
        inherit lib;
        systemdLib = systemdLib.forVersion version;
      }
    else
      _: unit: {
        inherit unit;
        rendered = false;
        reason = "unsupported-version";
        problems = [ ];
      };

  render =
    package: name: unit:
    let
      result = convert package name unit;
    in
    if result.rendered && unit.unit.drvPath != (native.makeUnit name unit).drvPath then
      {
        inherit unit;
        rendered = false;
        reason = "custom-unit-derivation";
        problems = [ ];
      }
    else if result.rendered then
      result
      // {
        unit = result.unit // {
          unit = native.makeUnit name result.unit;
        };
      }
    else
      result;

  # At this boundary NixOS has already merged service options and raw units.
  # Leave NixOS in charge of deployment, drop-ins, enablement, and packaged units.
  generateUnits =
    args:
    native.generateUnits (
      args
      // {
        units = lib.mapAttrs (
          name: unit: (render (args.package or config.systemd.package) name unit).unit
        ) args.units;
      }
    );

  report =
    package: units: lib.mapAttrs (name: unit: removeAttrs (render package name unit) [ "unit" ]) units;

  allReports = {
    system = report config.systemd.package (
      removeAttrs config.systemd.units config.systemd.suppressedSystemUnits
    );
    user = report config.systemd.package config.systemd.user.units;
  }
  // lib.optionalAttrs config.boot.initrd.enable {
    initrd = report config.boot.initrd.systemd.package (
      removeAttrs config.boot.initrd.systemd.units config.boot.initrd.systemd.suppressedUnits
    );
  };
in
{
  _module.args.utils = lib.mkForce (
    nativeUtils
    // {
      systemdUtils = nativeUtils.systemdUtils // {
        lib = native // {
          inherit generateUnits;
        };
      };
    }
  );
  system.build.systemdNixReport = pkgs.writeText "systemd-nix-report.json" (
    builtins.toJSON allReports
  );
}
