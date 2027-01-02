{ inputs, pkgs, ... }:
let
  python = pkgs.python3.withPackages (p: [ p.mcp ]);
  client = pkgs.writeText "exercise-mcp.py" ''
    import asyncio
    import sys
    from uuid import uuid4
    from mcp import Client

    async def main():
        async with Client("http://127.0.0.1:8000/mcp", mode="legacy") as client:
            async def call(name, **args):
                result = await client.call_tool(name, args)
                assert not result.is_error, result.content
                return result.structured_content

            context = await call("context")
            cwd = context["scratch"]
            assert set(context["tools"]) == {tool.name for tool in (await client.list_tools()).tools}
            command = ["bash", "-ec", "id -un >> runs; cat runs; while ! test -f finish; do sleep 1; done"]

            async def wait(job, state):
                async with asyncio.timeout(30):
                    while True:
                        output = await call("output", id=job["id"])
                        if output["job"]["state"] == state:
                            return output
                        await asyncio.sleep(0.2)

            if sys.argv[1] == "offline":
                result = await client.call_tool("jobs", {})
                assert result.is_error and result.structured_content["code"] == "queue_unavailable"
                return

            if sys.argv[1] == "resume":
                replay = await call("submit", cwd=cwd, argv=command, request_id=sys.argv[2])
                assert replay["id"] == sys.argv[2]
                jobs = (await call("jobs"))["jobs"]
                assert len(jobs) == 5 and sys.argv[2] in {job["id"] for job in jobs}
                await call("exec", cwd=cwd, argv=["touch", "finish"])
                assert (await call("read_file", cwd=cwd, path="runs"))["text"] == "zoltar\n"
                output = await wait(replay, "success")
                assert output["text"] == "zoltar\n", output
                return

            result = await call("exec", cwd=cwd, argv=["id", "-un"])
            assert result["stdout"] == "zoltar\n", result
            denied = await call("exec", cwd=cwd, argv=["sudo", "-n", "id", "-u"])
            assert denied["exit_code"] != 0
            for path in ["/run/key", "/run/credentials/workstation-tunnel.service/runtime-key"]:
                denied = await client.call_tool("read_file", {"cwd": cwd, "path": path})
                assert denied.is_error and denied.structured_content["code"] == "permission_denied", denied
            result = await call("exec", cwd=cwd, argv=["head", "-c", "100000", "/dev/zero"])
            assert result["stdout_truncated"] and len(result["stdout"]) == 65536
            await call("write_file", cwd=cwd, path="sample", text="before\n", revision=None)
            patch = "diff --git a/sample b/sample\n--- a/sample\n+++ b/sample\n@@ -1 +1 @@\n-before\n+after\n"
            await call("apply_patch", cwd=cwd, patch=patch)
            assert (await call("read_file", cwd=cwd, path="sample"))["text"] == "after\n"

            async def submit(*args):
                return await call("submit", cwd=cwd, argv=args, request_id=str(uuid4()))

            job = await submit("sleep", "300")
            await wait(job, "running")
            await call("cancel", id=job["id"])
            await wait(job, "cancelled")
            job = await submit("git", "config", "user.name")
            assert (await wait(job, "success"))["text"] == "Zoltar\n"
            job = await submit("bash", "-ec", "test -r ~/AGENTS.md && tokei --version && echo private-canary")
            assert "private-canary" in (await wait(job, "success"))["text"]
            expression = 'derivation { name = "expected-failure"; system = builtins.currentSystem; builder = "${pkgs.coreutils}/bin/false"; }'
            failure = await submit("nix-build", "--no-out-link", "--expr", expression)
            assert "expected-failure" in (await wait(failure, "failed"))["text"]
            last = await submit(*command)
            await wait(last, "running")
            async with asyncio.timeout(15):
                while not (await call("output", id=last["id"]))["text"]:
                    await asyncio.sleep(0.2)
            print(last["id"])

    asyncio.run(main())
  '';
in
pkgs.testers.runNixOSTest {
  name = "workstation-services";
  # Use a VM for nftables socket ownership and real Home Manager activation.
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
    client = "sudo -u workstation-tunnel ${python}/bin/python ${client} "
    machine.start()
    machine.wait_for_unit("home-manager-zoltar.service")
    machine.wait_for_open_port(8000)
    machine.wait_until_succeeds("test -f /run/polled", timeout=45)
    metrics = "/var/lib/prometheus-node-exporter-textfile/workstation-probe/workstation.prom"
    machine.fail(f"test -f {metrics}")
    machine.succeed("systemctl start workstation-probe")
    machine.succeed(f"test $(grep -c '^workstation_probe_success.* 1' {metrics}) -eq 8")
    machine.fail("sudo -u operator curl -sS http://127.0.0.1:8000/mcp")
    machine.succeed("sudo -iu zoltar bash -lc 'test -r ~/AGENTS.md && tokei --version'")
    job_id = machine.succeed(client + "exercise").strip()
    machine.succeed("systemctl stop workstation-tunnel", "rm /run/polled", "echo rotated > /run/key")
    machine.succeed("systemctl restart workstation-mcp", "systemctl start workstation-tunnel")
    machine.wait_until_succeeds("test -f /run/polled", timeout=45)
    machine.wait_for_open_port(8000)
    machine.succeed(client + "resume " + job_id)
    machine.succeed("systemctl stop workstation-jobs")
    machine.succeed(client + "offline")
    machine.succeed("systemctl start workstation-probe")
    machine.succeed(f"grep 'check=\"queue\".* 0' {metrics}")
    machine.succeed("systemctl start workstation-jobs")
    machine.wait_until_succeeds(client + "resume " + job_id, timeout=30)
    machine.fail("journalctl -u workstation-mcp -u workstation-jobs | grep private-canary")
    def workspace(command):
        machine.succeed(f"sudo -iu zoltar bash -ec 'cd src && {command}'")

    workspace("git init && echo base > sample && git add sample && git commit -m base")
    workspace("git clone --no-local . ../canonical && echo changed > sample && echo private > .env")
    logs = "/var/lib/workstation-jobs/task_logs"
    machine.succeed(f"mountpoint {logs}")
    machine.fail(f"sudo -u zoltar dd if=/dev/zero of={logs}/pressure bs=1M count=160")
    machine.succeed(f"test $(stat -c %s {logs}/pressure) -gt 0")
    machine.succeed(client + "resume " + job_id)
    machine.succeed("systemctl restart home-manager-zoltar")
    workspace("grep -x changed sample && grep -x private .env")
    workspace("git diff HEAD -- sample > ../edit.patch")
    workspace("git clone ../canonical ../restored && git -C ../restored apply ../edit.patch")
    workspace("grep -x changed ../restored/sample && test ! -e ../restored/.env")
    machine.succeed(f"sudo -u zoltar rm {logs}/pressure")
    machine.succeed("systemctl start workstation-probe")
    machine.succeed(f"grep '^workstation_job_log_free_bytes [1-9]' {metrics}")
  '';
}
