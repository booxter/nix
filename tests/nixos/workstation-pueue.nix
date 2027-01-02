{ pkgs, ... }:
let
  settings = (pkgs.formats.yaml { }).generate "pueue.yml" {
    shared = {
      pueue_directory = "/var/lib/workstation-jobs";
      runtime_directory = "/run/workstation-jobs";
      unix_socket_path = "/run/workstation-jobs/control.sock";
    };
  };
in
pkgs.testers.runNixOSTest {
  name = "workstation-pueue";

  # A real reboot must tear down /run while retaining the queue and logs.
  nodes.machine = {
    virtualisation.emptyDiskImages = [ 2048 ];
    virtualisation.fileSystems."/var/lib/workstation-jobs" = {
      device = "/dev/vdb";
      fsType = "ext4";
      autoFormat = true;
    };
    users.users.agent.isNormalUser = true;
    users.users.operator.isNormalUser = true;
    environment.systemPackages = [
      pkgs.pueue
      pkgs.jq
    ];
    environment.etc."workstation-pueue.yml".source = settings;
    systemd.services.workstation-jobs = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig = {
        User = "agent";
        ExecStart = "${pkgs.pueue}/bin/pueued -c /etc/workstation-pueue.yml";
        StateDirectory = "workstation-jobs";
        StateDirectoryMode = "0700";
        RuntimeDirectory = "workstation-jobs";
        RuntimeDirectoryMode = "0700";
        UMask = "0077";
      };
    };
  };

  testScript = ''
    import shlex

    client = "pueue -c /etc/workstation-pueue.yml"
    queue = "sudo -Hu agent " + client

    def connect():
        machine.wait_for_unit("workstation-jobs.service")
        machine.wait_until_succeeds(f"{queue} status", timeout=30)
        machine.fail(f"sudo -Hu operator {client} status")

    def submit(command):
        return int(machine.succeed(f"cd /tmp && {queue} add -p {shlex.quote(command)}"))

    def expect(job, condition):
        query = f'.tasks["{job}"].status | {condition}'
        machine.wait_until_succeeds(
            f"{queue} status --json | jq -e {shlex.quote(query)}", timeout=30
        )

    machine.start()
    connect()
    success = submit("id -un")
    expect(success, '.Done.result == "Success"')
    machine.succeed(f"{queue} log {success} | grep -x agent")
    failed = submit("exit 17")
    expect(failed, ".Done.result.Failed == 17")
    large = submit("head -c 4194304 /dev/zero | tr '\\0' x")
    expect(large, '.Done.result == "Success"')
    machine.succeed(f"test $(stat -c %s /var/lib/workstation-jobs/task_logs/{large}.log) -eq 4194304")

    running = submit("sleep 300")
    expect(running, 'has("Running")')
    queued = submit("echo next")
    expect(queued, 'has("Queued")')
    machine.succeed(f"{queue} kill {running}")
    expect(running, '.Done.result == "Killed"')
    expect(queued, '.Done.result == "Success"')

    interrupted = submit("sleep 300")
    expect(interrupted, 'has("Running")')
    machine.succeed("systemctl restart workstation-jobs")
    connect()
    expect(interrupted, '.Done.result == "Killed"')
    expect(failed, ".Done.result.Failed == 17")

    rebooted = submit("sleep 300")
    expect(rebooted, 'has("Running")')
    machine.shutdown()
    machine.start()
    connect()
    expect(rebooted, '.Done.result == "Killed"')
    machine.succeed(f"{queue} log {success} | grep -x agent")
    machine.succeed(f"{queue} clean")
    machine.fail(f"test -e /var/lib/workstation-jobs/task_logs/{large}.log")
  '';
}
