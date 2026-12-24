{ pkgs, ... }:
let
  storeRoot = "/var/lib/test-store";
  remote = "local?root=${storeRoot}";
in
pkgs.testers.runNixOSTest {
  name = "nix-maintenance";

  nodes.machine =
    { config, lib, ... }:
    {
      imports = [
        ../../nixos/_mixins/maintenance
        ../../nixos/_mixins/nix/maintenance.nix
        ../../common/_mixins/observability/textfiles.nix
      ];
      options.host.attic.realmServers = lib.mkOption { default = { }; };
      options.host.observability.enable = lib.mkEnableOption "observability";

      config = {
        # Optimising the VM's entire system closure would copy it into the writable overlay.
        systemd.services.nix-gc.environment.NIX_REMOTE = remote;
        systemd.services.nix-optimise.environment.NIX_REMOTE = remote;

        services.timesyncd.enable = false;
        time.timeZone = "UTC";
        _module.args.fleetInventory.maintenanceSchedules.machine = {
          nix-gc = {
            actions = [ "nix-gc" ];
            every.weeks = 1;
            start = {
              weekday = "Sun";
              hour = 1;
              minute = 0;
            };
            durationMinutes = 15;
            recoveryMinutes = 0;
          };
          nix-optimise = {
            actions = [ "nix-optimise" ];
            every.days = 1;
            start = {
              hour = 1;
              minute = 30;
            };
            durationMinutes = 20;
            recoveryMinutes = 0;
          };
        };

        environment.etc."check-maintenance".source = pkgs.writeShellScript "check-maintenance" ''
          exec ${lib.escapeShellArgs config.host.maintenance.guards.systemd}
        '';
        systemd.services.nix-gc.preStart = ''
          while test -e /run/pause-gc; do
            sleep 0.1
          done
        '';
      };
    };

  testScript = ''
    from datetime import timedelta

    machine.start()
    machine.wait_for_unit("multi-user.target")

    def add_file(name):
        machine.succeed(f"echo duplicate > /tmp/{name}")
        path = machine.succeed(f"NIX_REMOTE='${remote}' nix-store --add /tmp/{name}")
        return "${storeRoot}" + path.strip()

    def wait_for_skip(unit):
        # The manager can unload a skipped unit before we query its Result.
        machine.wait_until_succeeds(
            f"journalctl -b -u {unit}.service --grep='Skipped due to .*exec-condition'",
            timeout=timedelta(seconds=30),
        )

    with subtest("only the planned timers trigger native store services"):
        timers = []
        for unit in ("nix-gc", "nix-optimise"):
            assert not machine.succeed(f"systemctl show {unit}.service -p TriggeredBy --value").strip()
            (timer,) = machine.succeed(f"systemctl show {unit}-scheduled.service -p TriggeredBy --value").split()
            machine.wait_for_unit(timer)
            timers.append(timer)
        units = " ".join(timers)
        machine.succeed(f"systemctl stop {units}", "date --set 'next Sunday 00:30'", f"systemctl start {units}")

    with subtest("scheduled GC holds upgrades and excludes optimisation during an overrun"):
        garbage = add_file("garbage")
        machine.succeed("touch /run/pause-gc", "date --set 01:01")
        machine.wait_until_succeeds("systemctl show nix-gc.service -p SubState --value | grep -x start-pre")
        assert machine.execute("/etc/check-maintenance")[0] == 75
        machine.succeed("date --set 01:31")
        wait_for_skip("nix-optimise")
        machine.succeed("rm /run/pause-gc")
        machine.wait_until_succeeds(f"test ! -e {garbage}")
        machine.wait_until_succeeds("/etc/check-maintenance")

    with subtest("daily optimisation deduplicates identical store files"):
        first = add_file("first")
        second = add_file("second")
        machine.fail(f"test {first} -ef {second}")
        machine.succeed("date --set 'tomorrow 01:31'")
        machine.wait_until_succeeds(f"test {first} -ef {second}")
        machine.wait_until_succeeds("/etc/check-maintenance")

    with subtest("a missed GC window skips the timer but permits manual collection"):
        machine.succeed("date --set 'next Sunday 01:20'")
        wait_for_skip("nix-gc-scheduled")
        machine.wait_until_succeeds("/etc/check-maintenance")
        machine.succeed(f"test -e {first}", "systemctl start nix-gc.service")
        machine.succeed(f"test ! -e {first}")
  '';
}
