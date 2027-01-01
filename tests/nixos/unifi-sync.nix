{ pkgs, ... }:
let
  sync =
    payload:
    import ../../nixos/_mixins/site-ip/unifi/sync.nix {
      inherit pkgs;
      inherit (pkgs) systemd;
      environment.PAYLOAD = payload;
      executable = pkgs.writeShellScript "apply-payload" ''
        set -eu
        echo "$PAYLOAD" >> "$STATE_DIRECTORY/runs"
        while [ -e /run/hold ]; do
          sleep 0.1
        done
        test ! -e /run/fail
      '';
    };
  old = sync "old";
  current = sync "current";
  oldUnit = pkgs.writeText "old.conf" ''
    [Service]
    Environment=PAYLOAD=old
    ExecStart=
    ExecStart=${old.serviceConfig.ExecStart}
  '';
in
pkgs.testers.runNixOSTest {
  name = "unifi-sync";

  containers.machine = {
    systemd.services.unifi-sync = {
      environment.PAYLOAD = "current";
      serviceConfig = current.serviceConfig // {
        Type = "oneshot";
        User = "nobody";
        ProtectSystem = "strict";
      };
    };
    systemd.timers.unifi-sync.timerConfig = {
      OnActiveSec = "1s";
      AccuracySec = "10ms";
    };
  };

  testScript = ''
    machine.start()
    machine.wait_for_unit("multi-user.target")
    state = "/var/lib/unifi-sync"
    stamp = f"{state}/last-applied-payload"
    dropin = "/run/systemd/system/unifi-sync.service.d"
    activate = "${current.activate}"

    def runs():
        return machine.succeed(f"cat {state}/runs").splitlines()

    with subtest("an old timer run overlaps activation"):
        machine.succeed(
            f"mkdir -p {dropin}",
            f"cp ${oldUnit} {dropin}/old.conf",
            "systemctl daemon-reload",
            "touch /run/hold",
            "systemctl start unifi-sync.timer",
        )
        machine.wait_until_succeeds(f"grep -qsx old {state}/runs", timeout=15)
        machine.succeed(
            f"rm {dropin}/old.conf",
            f"systemd-run --no-block --remain-after-exit -p Type=oneshot --unit=activate-sync {activate}",
        )
        # Release the timer only once activation is waiting on the same job.
        machine.wait_until_succeeds("pgrep -f 'systemctl start unifi-sync[.]service$'", timeout=15)
        machine.succeed("rm /run/hold")
        machine.wait_for_unit("activate-sync.service")
        assert runs() == ["old", "current"]

    with subtest("unchanged configuration skips activation"):
        machine.succeed(activate)
        assert runs() == ["old", "current"]

    with subtest("a failed change preserves the last success and can be retried"):
        previous = machine.succeed(f"cat {stamp}")
        machine.succeed(f"cp ${oldUnit} {dropin}/old.conf", "touch /run/fail")
        machine.fail("${old.activate}")
        assert machine.succeed(f"cat {stamp}") == previous
        machine.succeed("rm /run/fail", "${old.activate}")
        assert machine.succeed(f"cat {stamp}") != previous
        assert runs() == ["old", "current", "old", "old"]
  '';
}
