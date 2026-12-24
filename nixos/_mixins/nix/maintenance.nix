{
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  hasAttic = config.host.attic.realmServers != { };
  store = "nix-store-${config.networking.hostName}";
  timer = import ../maintenance/timer.nix pkgs;
  tools = pkgs.callPackage ../auto-upgrade/package {
    atomicFileWrites = pkgs.atomic-file-writes;
  };
  jobs = {
    nix-gc = {
      durationMinutes = 15;
      every = if hasAttic then { days = 1; } else { weeks = 1; };
    };
    nix-optimise.durationMinutes = 20;
  };
  names = builtins.attrNames jobs;
  scheduled = name: "${name}-scheduled";
  schedule =
    name:
    let
      slot = config.host.maintenance.schedules.${name};
      window = (pkgs.formats.json { }).generate "${name}-window.json" (
        import ../maintenance/window.nix lib slot
      );
      command = args: utils.escapeSystemdExecArgs ([ (lib.getExe tools) ] ++ args);
      checkPeer =
        peer:
        command [
          "check-units"
          "--unit"
          "${peer}.service"
        ];
    in
    lib.mkMerge [
      (timer (scheduled name) slot)
      {
        # A skipped timer can leave TRIGGER_UNIT set on the next manual start.
        # Only the timer goes through this window check.
        services.${scheduled name}.serviceConfig = {
          Type = "oneshot";
          ExecCondition = command [
            "check-window"
            "--config"
            window
          ];
          ExecStart = "${config.systemd.package}/bin/systemctl start ${name}.service";
        };
        services.${name}.serviceConfig.ExecCondition = map checkPeer (lib.remove name names);
      }
    ];
in
{
  host.maintenance.guardedUnits = lib.concatMap (name: [
    "${name}.service"
    "${scheduled name}.service"
  ]) names;
  host.maintenance.jobs = lib.mapAttrs (
    _: job:
    job
    // {
      window = "overnight";
      resources.groups.${store} = "exclusive";
    }
  ) jobs;

  # Keep the native services and let the planner own their timers.
  systemd = lib.mkMerge (map schedule names);
}
