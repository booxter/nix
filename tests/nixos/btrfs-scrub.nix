{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "btrfs-scrub";

  nodes.machine =
    { lib, ... }:
    {
      imports = [ ../../nixos/_mixins/storage/btrfs ];

      # Keep the scrub active long enough to cancel.
      host.storage.btrfs.scrubLimitMiBPerSec."/bulk" = 8;
      virtualisation.emptyDiskImages = [ 512 ];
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

    def wait_for_resume_service():
        machine.wait_until_succeeds(
            "test $(systemctl show btrfs-scrub-resume-bulk.service "
            "-p ExecMainExitTimestampMonotonic --value) -gt 0",
            timeout=60,
        )

    def wait_for_limited_scrub():
        machine.wait_until_succeeds(
            "btrfs scrub status /bulk | grep -E '^Status: +running'", timeout=30
        )
        limit = machine.succeed("cat /sys/fs/btrfs/*/devinfo/*/scrub_speed_max")
        assert int(limit) == 8 * 1024 * 1024, limit

    def next_month():
        deadline = machine.succeed(
            "systemctl show btrfs-scrub@bulk.timer -p NextElapseUSecRealtime --value"
        ).strip()
        machine.succeed(f"date --set='{deadline}'")
        wait_for_limited_scrub()

    def cancel():
        machine.succeed("systemctl stop btrfs-scrub@bulk.service")
        machine.succeed("btrfs scrub status /bulk | grep -E '^Status: +aborted'")

    with subtest("monthly timer starts the first scrub"):
        boot()
        wait_for_resume_service()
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
        wait_for_limited_scrub()
        wait_for_resume_service()
        finished = machine.succeed("btrfs scrub status /bulk")
        assert "Scrub resumed:" in finished, finished
        assert "finished" in finished, finished

    with subtest("boot leaves a completed scrub alone"):
        machine.shutdown()
        boot()
        wait_for_resume_service()
        assert machine.succeed("btrfs scrub status /bulk") == finished
  '';
}
