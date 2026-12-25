{ pkgs, ... }:
let
  # Simulate the disk boundary only. The VM driver supplies the current log.
  smartmontools = pkgs.writeShellScriptBin "smartctl" ''
    set -eu
    case "$2" in
      --scan)
        echo '${builtins.toJSON { devices = [ { name = "/dev/sda"; } ]; }}'
        ;;
      -t)
        test "$3" = short
        ${pkgs.coreutils}/bin/touch /run/test-started
        ;;
      -i)
        ${pkgs.coreutils}/bin/cat /run/disk.json
        ;;
      *)
        exit 1
        ;;
    esac
  '';
in
pkgs.testers.runNixOSTest {
  name = "smart-test";
  node.pkgs = pkgs.lib.mkForce (
    pkgs.extend (
      _: previous: {
        storage-observability = previous.storage-observability.override { inherit smartmontools; };
      }
    )
  );

  nodes.machine =
    { config, lib, ... }:
    {
      imports = [
        ../../nixos/_mixins/hardware/storage.nix
        ../../nixos/_mixins/hardware/disk-inventory.nix
        ../../nixos/_mixins/hardware/smart-test.nix
        ../../nixos/_mixins/maintenance
        ../../common/_mixins/observability/textfiles.nix
        ../../nixos/_mixins/observability/textfile-producers.nix
      ];
      options.host.observability.enable = lib.mkEnableOption "observability";

      config = {
        _module.args.fleetInventory.disks.machine.drives = [
          {
            serial = "TEST";
            model = "Fixture";
            bay = 7;
            row = 2;
            column = 2;
          }
          {
            serial = "ABSENT";
            model = "Test SSD";
            enduranceTB = 600;
            lifetimeYears = 5;
          }
        ];
        host.hardware.storage.smart.selfTests.enable = true;
        host.observability.enable = true;
        _module.args.fleetInventory.maintenanceSchedules.machine.smart-test = {
          actions = [ "smart-test" ];
          every.weeks = 1;
          start = {
            weekday = "Mon";
            hour = 1;
            minute = 50;
          };
          durationMinutes = 10;
          recoveryMinutes = 0;
        };
        services.timesyncd.enable = false;
        time.timeZone = "UTC";
        environment.etc."check-maintenance".source = pkgs.writeShellScript "check-maintenance" ''
          exec ${lib.escapeShellArgs config.host.maintenance.guards.systemd}
        '';
        environment.systemPackages = [ pkgs.curl ];
        services.prometheus.exporters.node = {
          enable = true;
          listenAddress = "127.0.0.1";
          enabledCollectors = [ "textfile" ];
          extraFlags = map (directory: "--collector.textfile.directory=${directory}") (
            builtins.attrValues config.host.observability.nodeExporter.textfile.directories
          );
        };
      };
    };

  testScript = ''
    import json
    import shlex

    def disk(status, hours):
        report = {
            "device": {"protocol": "ATA"},
            "serial_number": "TEST",
            "ata_smart_data": {
                "capabilities": {"self_tests_supported": True},
                "self_test": {"status": {"value": status}},
            },
            "ata_smart_self_test_log": {"standard": {"table": [{
                "type": {"value": 1}, "status": {"value": status}, "lifetime_hours": hours,
            }]}},
        }
        machine.succeed(f"echo {shlex.quote(json.dumps(report))} > /run/disk.json")

    def result(outcome):
        query = "curl -gfsS '127.0.0.1:9100/metrics?collect[]=textfile'"
        machine.wait_until_succeeds(f"""{query} | grep -F 'outcome="{outcome}"'""", timeout=30)
        metrics = machine.succeed(query)
        assert "node_textfile_scrape_error 0" in metrics, metrics
        (last,) = [float(line.split()[-1]) for line in metrics.splitlines()
                   if line.startswith("host_observability_smart_test_last_success_timestamp_seconds{")]
        return last

    machine.start()
    machine.wait_for_unit("multi-user.target")
    machine.wait_for_open_port(9100)

    with subtest("expected drives and budgets are independent of detection"):
        metrics = machine.succeed("curl -gfsS '127.0.0.1:9100/metrics?collect[]=textfile'")
        assert "node_textfile_scrape_error 0" in metrics
        bay, = [line for line in metrics.splitlines()
                if line.startswith("host_observability_disk_expected_info{") and 'serial="TEST"' in line]
        assert all(label in bay for label in ('bay="7"', 'bay_col="2"', 'bay_row="2"', 'model="Fixture"'))
        assert 'serial="TEST"' not in "\n".join(
            line for line in metrics.splitlines() if line.startswith("host_observability_disk_rated_bytes")
        )
        values = {
            line.split("{")[0]: float(line.split()[-1])
            for line in metrics.splitlines()
            if line.startswith("host_observability_disk_") and 'serial="ABSENT"' in line
        }
        assert values == {
            "host_observability_disk_expected_info": 1,
            "host_observability_disk_rated_bytes": 600_000_000_000_000,
            "host_observability_disk_daily_write_budget_bytes": 328_767_123_287,
        }, values

    disk(0, 100)
    (timer,) = machine.succeed("systemctl show smart-test.service -p TriggeredBy --value").split()
    machine.wait_for_unit(timer)
    machine.succeed(f"systemctl stop {timer}", "date --set 'next Monday 01:30'", f"systemctl start {timer}")

    with subtest("outside the window the runner leaves the disk idle"):
        machine.succeed("systemctl start smart-test", "test ! -e /run/test-started")
        machine.succeed("systemctl start smart-test-metrics")
        assert result("never") == 0

    with subtest("weekly timer holds disruptive work until a fresh result arrives"):
        machine.succeed("date --set 01:51")
        machine.wait_until_succeeds("test -e /run/test-started", timeout=30)
        assert machine.execute("/etc/check-maintenance")[0] == 75
        disk(0, 268)
        last = result("passed")
        assert last > 0
        machine.succeed("/etc/check-maintenance")

    for status, outcome in [(0x20, "interrupted"), (0x70, "failed")]:
        with subtest(f"{outcome} tests preserve the last successful completion"):
            machine.succeed("rm /run/test-started", "systemctl start --no-block smart-test")
            machine.wait_until_succeeds("test -e /run/test-started", timeout=30)
            disk(status, 269)
            assert result(outcome) == last
            machine.succeed("systemctl is-failed smart-test", "systemctl reset-failed smart-test")
  '';
}
