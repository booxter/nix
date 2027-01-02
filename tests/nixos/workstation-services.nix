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
            if sys.argv[1] == "offline":
                result = await client.call_tool("jobs", {})
                assert result.is_error and result.structured_content["code"] == "queue_unavailable"
                return

            if sys.argv[1] == "resume":
                jobs = (await call("jobs"))["jobs"]
                assert len(jobs) == 4 and sys.argv[2] in {job["id"] for job in jobs}
                output = await call("output", id=sys.argv[2])
                assert output["text"] == "zoltar\n", output
                return

            result = await call("exec", cwd=cwd, argv=["id", "-un"])
            assert result["stdout"] == "zoltar\n", result
            result = await call("exec", cwd=cwd, argv=["head", "-c", "100000", "/dev/zero"])
            assert result["stdout_truncated"] and len(result["stdout"]) == 65536
            await call("write_file", cwd=cwd, path="sample", text="before\n", revision=None)
            patch = "diff --git a/sample b/sample\n--- a/sample\n+++ b/sample\n@@ -1 +1 @@\n-before\n+after\n"
            await call("apply_patch", cwd=cwd, patch=patch)
            assert (await call("read_file", cwd=cwd, path="sample"))["text"] == "after\n"

            async def submit(*args):
                return await call("submit", cwd=cwd, argv=args, request_id=str(uuid4()))

            async def wait(job, state):
                async with asyncio.timeout(30):
                    while True:
                        output = await call("output", id=job["id"])
                        if output["job"]["state"] == state:
                            return output
                        await asyncio.sleep(0.2)

            job = await submit("sleep", "300")
            await wait(job, "running")
            await call("cancel", id=job["id"])
            await wait(job, "cancelled")
            job = await submit("git", "config", "user.name")
            assert (await wait(job, "success"))["text"] == "Zoltar\n"
            job = await submit("bash", "-ec", "test -r ~/AGENTS.md && tokei --version && echo private-canary")
            assert "private-canary" in (await wait(job, "success"))["text"]
            last = await submit("id", "-un")
            await wait(last, "success")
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
      ../../nixos/_mixins/workstation/identities.nix
      ../../nixos/_mixins/workstation/workspace.nix
      ../../nixos/_mixins/workstation/services.nix
    ];
    options.host.username = lib.mkOption { default = "operator"; };
    config = {
      _module.args.inputs = inputs;
      users.users.operator.isNormalUser = true;
      home-manager = {
        useGlobalPkgs = true;
        useUserPackages = true;
      };
      system.stateVersion = "25.11";
      virtualisation.memorySize = 2048;
    };
  };
  testScript = ''
    client = "sudo -u workstation-tunnel ${python}/bin/python ${client} "
    machine.start()
    machine.wait_for_unit("home-manager-zoltar.service")
    machine.wait_for_open_port(8000)
    machine.fail("sudo -u operator curl -sS http://127.0.0.1:8000/mcp")
    machine.succeed("sudo -iu zoltar bash -lc 'test -r ~/AGENTS.md && tokei --version'")
    job_id = machine.succeed(client + "exercise").strip()
    machine.succeed("systemctl restart workstation-mcp")
    machine.wait_for_open_port(8000)
    machine.succeed(client + "resume " + job_id)
    machine.succeed("systemctl stop workstation-jobs")
    machine.succeed(client + "offline")
    machine.succeed("systemctl start workstation-jobs")
    machine.wait_until_succeeds(client + "resume " + job_id, timeout=30)
    machine.fail("journalctl -u workstation-mcp -u workstation-jobs | grep private-canary")
    machine.succeed("sudo -iu zoltar bash -lc 'cd src && git init && touch dirty'")
    machine.succeed("systemctl restart home-manager-zoltar")
    machine.succeed("test -e /home/zoltar/src/dirty")
  '';
}
