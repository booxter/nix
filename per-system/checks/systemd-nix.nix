{
  inputs,
  lib,
  pkgs,
}:
let
  systemd = (import (inputs.systemd-nix + "/lib") { inherit lib; }).forSystemd pkgs.systemd;
  schedule = import ../../nixos/_mixins/maintenance/timer.nix pkgs "prune" {
    start = {
      calendar = "Sun 07:20";
      week = 0;
    };
    every.weeks = 2;
  };
  name = "prune-Sun-0720";
  timer = schedule.timers.${name};
  settings = {
    Timer = timer.timerConfig;
    Install.WantedBy = timer.wantedBy;
  };
  result = systemd.checkUnit "${name}.timer" settings;
  guard = systemd.checkDropIn "prune.service" {
    Service = schedule.services.prune.serviceConfig;
  };
  invalid = systemd.checkUnit "${name}.timer" (
    settings
    // {
      Timer = settings.Timer // {
        OnCalender = "Sun 07:20";
        AccuracySec = "not-a-timespan";
      };
    }
  );
in
assert lib.assertMsg (result.errors == [ ]) (lib.concatStringsSep "\n" result.errors);
assert lib.assertMsg (guard.errors == [ ]) (lib.concatStringsSep "\n" guard.errors);
assert lib.any (
  problem:
  problem.path == [
    "Timer"
    "OnCalender"
  ]
) invalid.problems;
assert lib.any (
  problem:
  problem.path == [
    "Timer"
    "AccuracySec"
  ]
) invalid.problems;
pkgs.writeText "systemd-nix-maintenance-timer" result.text
