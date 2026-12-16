{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "btrfs-scrub";

  nodes.machine =
    { lib, ... }:
    {
      imports = [ ../../nixos/_mixins/storage/btrfs ];

      virtualisation.emptyDiskImages = [
        {
          size = 512;
          # Limit reads to 8 MiB/s so the scrub stays active long enough to cancel.
          driveConfig.driveExtraOpts."throttling.bps-read" = "8388608";
        }
      ];
      virtualisation.fileSystems."/bulk" = {
        device = "/dev/vdb";
        fsType = "btrfs";
        autoFormat = true;
      };
      environment.systemPackages = [ pkgs.btrfs-progs ];
      services.timesyncd.enable = false;

      # Advance the guest clock to each monthly deadline without timer coalescing.
      systemd.timers."btrfs-scrub@".timerConfig.AccuracySec = lib.mkForce "1s";
      systemd.timers.btrfs-scrub-resume-bulk.timerConfig = {
        OnBootSec = lib.mkForce "1s";
        AccuracySec = "1s";
      };
    };

  testScript = ''
    def boot():
        machine.start()
        machine.wait_for_unit("bulk.mount")
        machine.wait_for_unit("btrfs-scrub@bulk.timer")
        machine.wait_until_succeeds(
            "test $(systemctl show btrfs-scrub-resume-bulk.service "
            "-p ExecMainExitTimestampMonotonic --value) -gt 0",
            timeout=60,
        )

    def next_month():
        deadline = machine.succeed(
            "systemctl show btrfs-scrub@bulk.timer -p NextElapseUSecRealtime --value"
        ).strip()
        machine.succeed(f"date --set='{deadline}'")
        machine.wait_until_succeeds(
            "btrfs scrub status /bulk | grep -E '^Status: +running'", timeout=30
        )

    def cancel():
        machine.succeed("systemctl stop btrfs-scrub@bulk.service")
        machine.succeed("btrfs scrub status /bulk | grep -E '^Status: +aborted'")

    with subtest("monthly timer starts the first scrub"):
        boot()
        machine.succeed("dd if=/dev/zero of=/bulk/data bs=1M count=128 conv=fsync")
        next_month()
        cancel()

    with subtest("next monthly timer resumes the canceled scrub"):
        next_month()
        machine.succeed("btrfs scrub status /bulk | grep '^Scrub resumed:'")
        cancel()

    with subtest("boot resumes the canceled scrub to completion"):
        machine.shutdown()
        boot()
        finished = machine.succeed("btrfs scrub status /bulk")
        assert "Scrub resumed:" in finished, finished
        assert "finished" in finished, finished

    with subtest("boot leaves a completed scrub alone"):
        machine.shutdown()
        boot()
        assert machine.succeed("btrfs scrub status /bulk") == finished
  '';
}
