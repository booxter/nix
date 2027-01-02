{ inputs, pkgs, ... }:
let
  python = pkgs.python3.withPackages (p: [ p.mcp ]);
  readContext = pkgs.writeText "read-context.py" ''
    import asyncio
    import json
    from mcp import Client, StdioServerParameters

    async def main():
        params = StdioServerParameters(command="${pkgs.lib.getExe pkgs.workstation-mcp}")
        async with Client(params, mode="legacy") as client:
            result = await client.call_tool("context")
            assert not result.is_error, result.content
            print(json.dumps(result.structured_content))

    asyncio.run(main())
  '';
in
pkgs.testers.runNixOSTest {
  name = "workstation-context";
  # nspawn tests cannot activate a NixOS specialisation.
  nodes.machine = {
    _module.args.inputs = inputs;
    imports = [ ../../nixos/_mixins/workstation/context.nix ];
    users.users.zoltar.isNormalUser = true;
    system.configurationRevision = "first";
    specialisation.updated.configuration = {
      system.configurationRevision = pkgs.lib.mkForce "second";
      users.users.zoltar.home = "/srv/zoltar";
    };
  };
  testScript = ''
    import json

    def check_context(revision, home):
        result = machine.succeed("sudo -Hu zoltar ${python}/bin/python ${readContext}")
        context = json.loads(result)
        assert context["revision"] == revision
        assert context["source"] == f"{home}/src"
        assert context["scratch"] == f"{home}/scratch"
        assert "AGENTS.md" in context["instructions"]
        assert "context" in context["tools"]

    machine.start()
    machine.wait_for_unit("multi-user.target")
    check_context("first", "/home/zoltar")
    machine.succeed("/run/current-system/specialisation/updated/bin/switch-to-configuration test")
    check_context("second", "/srv/zoltar")
  '';
}
