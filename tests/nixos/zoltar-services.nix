{ inputs, pkgs, ... }:
let
  python = pkgs.python3.withPackages (p: [ p.mcp ]);
  client = ./zoltar-services/client.py;
in
pkgs.testers.runNixOSTest {
  name = "zoltar-services";
  # Reboot with a persistent queue and a separate, deliberately small log disk.
  nodes.machine = { lib, ... }: {
    imports = [
      inputs.home-manager.nixosModules.home-manager
      ./lib/zoltar-tunnel.nix
      ../../common/_mixins/observability/textfiles.nix
      ../../nixos/_mixins/observability/textfile-producers.nix
      ../../nixos/zoltar/probe.nix
      ../../nixos/zoltar/identities.nix
      ../../nixos/zoltar/workspace.nix
      ../../nixos/zoltar/services.nix
    ];
    options.host.username = lib.mkOption { default = "operator"; };
    options.host.observability.enable = lib.mkOption { default = true; };
    options.host.observability.prometheusEndpoints = lib.mkOption { type = lib.types.attrs; };
    config = {
      _module.args.inputs = inputs;
      users.users.operator.isNormalUser = true;
      home-manager = {
        useGlobalPkgs = true;
        useUserPackages = true;
      };
      system.stateVersion = "25.11";
      system.configurationRevision = "initial";
      specialisation.updated.configuration.system.configurationRevision = lib.mkForce "updated";
      virtualisation.memorySize = 2048;
      virtualisation.emptyDiskImages = [ 128 ];
      virtualisation.fileSystems."/var/lib/zoltar-jobs/task_logs" = {
        device = "/dev/vdb";
        fsType = "ext4";
        autoFormat = true;
      };
      systemd.timers.zoltar-probe.timerConfig.OnBootSec = lib.mkForce "1h";
    };
  };
  testScript = ''
    import json

    client = "sudo -u zoltar-tunnel ${python}/bin/python ${client} "
    queue = "pueue -c /etc/zoltar-pueue.yml"
    metrics = "/var/lib/prometheus-node-exporter-textfile/zoltar-probe/zoltar.prom"
    logs = "/var/lib/zoltar-jobs/task_logs"

    def boot():
        machine.start()
        machine.wait_for_unit("home-manager-zoltar.service")
        machine.wait_for_open_port(8000)
        machine.wait_until_succeeds("test -f /run/polled", timeout=45)

    def workspace(command):
        machine.succeed(f"sudo -iu zoltar bash -ec 'cd src && {command}'")

    boot()
    with subtest("The operator cannot reach MCP or use the queue directly"):
        machine.fail("sudo -u operator curl -sS http://127.0.0.1:8000/mcp")
        machine.fail(f"sudo -Hu operator {queue} status")
        machine.succeed(client + "revision initial")
        machine.succeed("systemctl start zoltar-probe")
        machine.succeed(f"test $(grep -c '^zoltar_probe_success.* 1' {metrics}) -eq 8")

    with subtest("A running job survives key rotation and an MCP restart"):
        job_id = machine.succeed(client + "exercise ${pkgs.coreutils}/bin/false").strip()
        machine.wait_until_succeeds("grep -x zoltar /home/zoltar/scratch/runs", timeout=15)
        resume = client + "resume " + job_id
        machine.succeed("systemctl stop zoltar-tunnel zoltar-mcp")
        machine.succeed("rm /run/polled", "echo rotated > /run/key")
        machine.succeed("systemctl start zoltar-tunnel")
        machine.wait_until_succeeds("test -f /run/polled", timeout=45)
        machine.succeed(resume)
        machine.fail("journalctl -u zoltar-tunnel | grep -E 'first-key|rotated'")
        machine.fail("journalctl -u zoltar-mcp -u zoltar-jobs | grep private-canary")

    with subtest("Polling recovers after a tunnel crash"):
        machine.succeed("ss -lnt | grep 127.0.0.1:8080")
        machine.succeed("systemctl kill -s KILL zoltar-tunnel", "rm -f /run/polled")
        machine.wait_until_succeeds("test -f /run/polled", timeout=45)
        machine.wait_until_succeeds(
            "curl -fsS http://127.0.0.1:8080/metrics | grep -E '^commands_poll_last_successful_timestamp_seconds.* [1-9]'",
            timeout=15,
        )

    with subtest("Queue outages surface through MCP and monitoring"):
        machine.succeed("systemctl stop zoltar-jobs")
        machine.succeed(client + "offline")
        machine.succeed("systemctl start zoltar-probe")
        machine.succeed(f"grep 'check=\"queue\".* 0' {metrics}")
        machine.succeed("systemctl start zoltar-jobs")
        machine.wait_until_succeeds(resume, timeout=30)

    with subtest("Reboot preserves completed output and interrupts running jobs"):
        jobs = f"cd /tmp && sudo -Hu zoltar {queue}"
        running = machine.succeed(f"{jobs} add -p 'sleep 300'").strip()
        status = f"{jobs} status --json"
        machine.wait_until_succeeds(
            f"""{status} | ${pkgs.jq}/bin/jq -e '.tasks["{running}"].status.Running'""",
            timeout=30,
        )
        machine.shutdown()
        boot()
        tasks = json.loads(machine.succeed(status))["tasks"]
        assert tasks[running]["status"]["Done"]["result"] == "Killed"
        machine.succeed(resume)

    with subtest("A full log disk leaves receipts and dirty files intact during activation"):
        workspace("git init && echo base > sample && git add sample && git commit -m base")
        workspace("git clone --no-local . ../canonical && echo changed > sample && echo private > .env")
        machine.succeed(f"mountpoint {logs}")
        machine.fail(f"sudo -u zoltar dd if=/dev/zero of={logs}/pressure bs=1M count=160")
        machine.succeed(f"test $(stat -c %s {logs}/pressure) -gt 0")
        machine.succeed(resume)
        machine.succeed("/run/current-system/specialisation/updated/bin/switch-to-configuration test")
        machine.wait_for_open_port(8000)
        machine.succeed(client + "revision updated")
        workspace("grep -x changed sample && grep -x private .env")
        machine.succeed(f"sudo -u zoltar rm {logs}/pressure")
        machine.succeed("systemctl start zoltar-probe")
        machine.succeed(f"grep '^zoltar_job_log_free_bytes [1-9]' {metrics}")

    with subtest("Recover only the reviewed edit"):
        workspace("git diff HEAD -- sample > ../edit.patch")
        workspace("git clone ../canonical ../restored && git -C ../restored apply ../edit.patch")
        workspace("grep -x changed ../restored/sample && test ! -e ../restored/.env")
  '';
}
