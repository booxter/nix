{ inputs, pkgs, ... }:
let
  timer = import ../../nixos/_mixins/maintenance/timer.nix pkgs;
in
pkgs.testers.runNixOSTest {
  name = "maintenance-timer";

  # Changing the system clock requires a VM with its own wall clock.
  nodes.machine =
    { config, ... }:
    {
      imports = [ ../../nixos/_mixins/systemd-nix ];
      _module.args.inputs = inputs;
      services.timesyncd.enable = false;
      time.timeZone = "UTC";
      specialisation.later.configuration.system.nixos.tags = [ "later" ];

      systemd = pkgs.lib.mkMerge [
        (timer "prune" {
          start.calendar = if config.specialisation == { } then "Sun 07:20" else "Sun 07:00";
          every.weeks = 1;
        })
        {
          services.prune = {
            serviceConfig.Type = "oneshot";
            script = ''
              date +%F >> /run/prune-runs
            '';
          };
        }
      ];
    };

  testScript = ''
    machine.start()
    machine.wait_for_unit("multi-user.target")
    original = machine.succeed("readlink -f /run/current-system").strip()

    def run_next_sunday(time):
        machine.succeed(f"date --set 'next Sunday {time}'")
        today = machine.succeed("date +%F").strip()
        machine.wait_until_succeeds(f"grep -Fx {today} /run/prune-runs", timeout=30)
        return today

    with subtest("moving a completed job later skips the elapsed slot on switch"):
        first = run_next_sunday("07:01")
        machine.succeed(
            "date --set 08:00",
            f"{original}/specialisation/later/bin/switch-to-configuration test",
        )
        second = run_next_sunday("07:21")
        assert machine.succeed("cat /run/prune-runs").splitlines() == [first, second]

    with subtest("rollback restores the original schedule without replaying it"):
        machine.succeed("date --set 08:00", f"{original}/bin/switch-to-configuration test")
        third = run_next_sunday("07:01")
        assert machine.succeed("cat /run/prune-runs").splitlines() == [first, second, third]
  '';
}
