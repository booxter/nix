{ lib, pkgs }:
let
  host = realm: {
    inherit realm;
    platform = "nixos";
  };
  machine =
    jobs:
    lib.evalModules {
      modules = [
        ../../nixos/_mixins/maintenance/jobs.nix
        { host.maintenance.jobs = jobs; }
      ];
    };
  plans = import ../../lib/maintenance/collect.nix {
    inherit lib;
    fleetInventory = {
      maintenance = import ../../inventory/maintenance.nix;
      hosts = {
        source = host "home";
        storage = host "home";
        other = host "lab";
        laptop = {
          realm = "home";
          platform = "darwin";
        };
      };
    };
    nixosConfigurations = {
      source = machine {
        backup = {
          window = "overnight";
          durationMinutes = 15;
          resources.hosts.storage = "shared";
        };
      };
      storage = machine { };
      other = machine { };
    };
  };
in
assert
  builtins.attrNames plans.home.hosts == [
    "source"
    "storage"
  ];
assert plans.home.hosts.source.backup.cadence == "daily";
assert plans.lab.hosts == { other = { }; };
pkgs.writeText "maintenance-input.json" (builtins.toJSON plans.home)
