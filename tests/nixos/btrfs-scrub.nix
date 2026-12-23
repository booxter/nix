{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "btrfs-scrub";

  nodes.machine =
    { config, lib, ... }:
    {
      imports = [
        ../../nixos/_mixins/storage/btrfs
        ../../common/_mixins/observability/textfiles.nix
        ../../nixos/_mixins/observability/textfile-producers.nix
        { options.host.observability.enable = lib.mkEnableOption "observability"; }
      ];
      host.observability.enable = true;

      # Keep the scrub active long enough to cancel.
      host.storage.btrfs.scrubLimitMiBPerSec."/bulk" = 8;
      specialisation.faster.configuration.host.storage.btrfs.scrubLimitMiBPerSec."/bulk" = lib.mkForce 16;
      virtualisation.emptyDiskImages = [ 512 ];
      virtualisation.fileSystems."/bulk" = {
        device = "/dev/vdb";
        fsType = "btrfs";
        autoFormat = true;
      };
      environment.systemPackages = [
        pkgs.btrfs-progs
        pkgs.curl
      ];
      services.prometheus.exporters.node = {
        enable = true;
        listenAddress = "127.0.0.1";
        enabledCollectors = [ "textfile" ];
        extraFlags = [
          "--collector.textfile.directory=${config.host.observability.nodeExporter.textfile.directories.btrfs-scrub-metrics}"
        ];
      };
      services.timesyncd.enable = false;

      # Advance the guest clock to each monthly deadline without timer coalescing.
      systemd.timers."btrfs-scrub@".timerConfig.AccuracySec = lib.mkForce "1s";
      systemd.timers."btrfs-scrub-resume@".timerConfig = {
        OnBootSec = lib.mkForce "1s";
        AccuracySec = "1s";
      };
    };

  testScript = ''
    def boot():
        machine.start()
        machine.wait_for_unit("bulk.mount")
        machine.wait_for_unit("btrfs-scrub@bulk.timer")
        machine.wait_for_unit("btrfs-scrub-metrics.timer")
        machine.wait_for_open_port(9100)

    def collect(status):
        machine.succeed("systemctl start btrfs-scrub-metrics.service")
        metrics = machine.succeed("curl -gfsS '127.0.0.1:9100/metrics?collect[]=textfile'")
        assert "node_textfile_scrape_error 0" in metrics, metrics
        prefix = "host_observability_btrfs_scrub_"
        assert f'{prefix}status{{mountpoint="/bulk",status="{status}"}} 1' in metrics, metrics
        (last,) = [
            float(line.split()[-1])
            for line in metrics.splitlines()
            if line.startswith(prefix + "last_success_timestamp_seconds{")
        ]
        return last

    def wait_for_boot_check():
        machine.wait_until_succeeds(
            "test $(systemctl show btrfs-scrub-resume@bulk.service "
            "-p InactiveEnterTimestampMonotonic --value) -gt 0",
            timeout=60,
        )
        machine.fail("systemctl is-failed btrfs-scrub-resume@bulk.service")

    def wait_for_limited_scrub(mib_per_second=8):
        machine.wait_until_succeeds(
            "btrfs scrub status /bulk | grep -E '^Status: +running'", timeout=30
        )
        limit = machine.succeed("cat /sys/fs/btrfs/*/devinfo/*/scrub_speed_max")
        assert int(limit) == mib_per_second * 1024 * 1024, limit

    def next_month():
        deadline = machine.succeed(
            "systemctl show btrfs-scrub@bulk.timer -p NextElapseUSecRealtime --value"
        ).strip()
        machine.succeed(f"date --set='{deadline}'")
        wait_for_limited_scrub()

    def cancel():
        machine.succeed("systemctl stop btrfs-scrub@bulk.service", timeout=10)
        machine.succeed("btrfs scrub status /bulk | grep -E '^Status: +aborted'", timeout=10)
        assert collect("aborted") == 0

    with subtest("monthly timer starts the first scrub"):
        boot()
        wait_for_boot_check()
        assert collect("never") == 0
        machine.succeed("dd if=/dev/zero of=/bulk/data bs=1M count=192 conv=fsync")
        next_month()
        assert collect("running") == 0
        cancel()

    with subtest("next monthly timer resumes the canceled scrub"):
        next_month()
        machine.succeed("btrfs scrub status /bulk | grep '^Scrub resumed:'")
        cancel()

    with subtest("boot resumes the canceled scrub"):
        machine.shutdown()
        boot()
        wait_for_limited_scrub()
        machine.succeed("btrfs scrub status /bulk | grep '^Scrub resumed:'")
        assert collect("running") == 0

    with subtest("switching limits stops the boot scrub and resumes from its checkpoint"):
        machine.succeed(
            "/run/current-system/specialisation/faster/bin/switch-to-configuration test",
            timeout=60,
        )
        wait_for_limited_scrub(16)
        machine.wait_until_succeeds(
            "btrfs scrub status /bulk | grep -E '^Status: +finished'", timeout=60
        )
        finished = machine.succeed("btrfs scrub status /bulk")
        assert "Scrub resumed:" in finished, finished
        completed = collect("finished")
        assert completed > 0

    with subtest("boot leaves a completed scrub alone"):
        machine.shutdown()
        boot()
        wait_for_boot_check()
        assert machine.succeed("btrfs scrub status /bulk") == finished
        assert collect("finished") == completed

    with subtest("a new scrub retains the previous successful completion"):
        next_month()
        assert collect("running") == completed
        machine.succeed("systemctl stop btrfs-scrub@bulk.service")
        assert collect("aborted") == completed

    with subtest("a failed status query fails the boot check"):
        # /run is tmpfs, so Btrfs cannot read a scrub status from it.
        machine.fail("systemctl start btrfs-scrub-resume@run.service")
        machine.succeed("systemctl is-failed btrfs-scrub-resume@run.service")
  '';
}
