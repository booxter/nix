{ inputs, pkgs, ... }:
let
  python = pkgs.python3.withPackages (p: [ p.mcp ]);
  client = ./workstation-services/client.py;
in
pkgs.testers.runNixOSTest {
  name = "workstation-services";
  # Reboot with a persistent queue and a separate, deliberately small log disk.
  nodes.machine = { lib, ... }: {
    imports = [
      inputs.home-manager.nixosModules.home-manager
      ./lib/workstation-tunnel.nix
      ../../common/_mixins/observability/textfiles.nix
      ../../nixos/_mixins/observability/textfile-producers.nix
      ../../nixos/_mixins/workstation/probe.nix
      ../../nixos/_mixins/workstation/identities.nix
      ../../nixos/_mixins/workstation/workspace.nix
      ../../nixos/_mixins/workstation/services.nix
    ];
    options.host.username = lib.mkOption { default = "operator"; };
    options.host.observability.enable = lib.mkOption { default = true; };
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
      virtualisation.fileSystems."/var/lib/workstation-jobs/task_logs" = {
        device = "/dev/vdb";
        fsType = "ext4";
        autoFormat = true;
      };
      systemd.timers.workstation-probe.timerConfig.OnBootSec = lib.mkForce "1h";
    };
  };
  testScript = ''
    import json

    client = "sudo -u workstation-tunnel ${python}/bin/python ${client} "
    queue = "pueue -c /etc/workstation-pueue.yml"
    metrics = "/var/lib/prometheus-node-exporter-textfile/workstation-probe/workstation.prom"
    logs = "/var/lib/workstation-jobs/task_logs"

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
        machine.succeed("systemctl start workstation-probe")
        machine.succeed(f"test $(grep -c '^workstation_probe_success.* 1' {metrics}) -eq 8")

    with subtest("A running job survives key rotation and an MCP restart"):
        job_id = machine.succeed(client + "exercise ${pkgs.coreutils}/bin/false").strip()
        machine.wait_until_succeeds("grep -x zoltar /home/zoltar/scratch/runs", timeout=15)
        resume = client + "resume " + job_id
        machine.succeed("systemctl stop workstation-tunnel workstation-mcp")
        machine.succeed("rm /run/polled", "echo rotated > /run/key")
        machine.succeed("systemctl start workstation-tunnel")
        machine.wait_until_succeeds("test -f /run/polled", timeout=45)
        machine.succeed(resume)
        machine.fail("journalctl -u workstation-tunnel | grep -E 'first-key|rotated'")
        machine.fail("journalctl -u workstation-mcp -u workstation-jobs | grep private-canary")

    with subtest("Polling recovers after a tunnel crash"):
        machine.succeed("ss -lnt | grep 127.0.0.1:8080")
        machine.succeed("systemctl kill -s KILL workstation-tunnel", "rm -f /run/polled")
        machine.wait_until_succeeds("test -f /run/polled", timeout=45)
        machine.wait_until_succeeds(
            "curl -fsS http://127.0.0.1:8080/metrics | grep -E '^commands_poll_last_successful_timestamp_seconds.* [1-9]'",
            timeout=15,
        )

    with subtest("Queue outages surface through MCP and monitoring"):
        machine.succeed("systemctl stop workstation-jobs")
        machine.succeed(client + "offline")
        machine.succeed("systemctl start workstation-probe")
        machine.succeed(f"grep 'check=\"queue\".* 0' {metrics}")
        machine.succeed("systemctl start workstation-jobs")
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
        machine.succeed("systemctl start workstation-probe")
        machine.succeed(f"grep '^workstation_job_log_free_bytes [1-9]' {metrics}")

    with subtest("Recover only the reviewed edit"):
        workspace("git diff HEAD -- sample > ../edit.patch")
        workspace("git clone ../canonical ../restored && git -C ../restored apply ../edit.patch")
        workspace("grep -x changed ../restored/sample && test ! -e ../restored/.env")
  '';
}
