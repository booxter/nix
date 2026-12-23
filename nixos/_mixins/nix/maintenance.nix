{
  config,
  lib,
  pkgs,
  ...
}:
let
  hasAttic = config.host.attic.realmServers != { };
  store = "nix-store-${config.networking.hostName}";
  timer = import ../maintenance/timer.nix pkgs;
  jobs = {
    nix-gc = {
      durationMinutes = 15;
      every = if hasAttic then { days = 1; } else { weeks = 1; };
    };
    nix-optimise.durationMinutes = 20;
  };
in
{
  host.maintenance.jobs = lib.mapAttrs (
    _: job:
    job
    // {
      window = "overnight";
      resources.groups.${store} = "exclusive";
    }
  ) jobs;

  # Keep the native services and let the planner own their timers.
  systemd = lib.mkMerge (
    lib.mapAttrsToList (name: _: timer name config.host.maintenance.schedules.${name}) jobs
  );
}
