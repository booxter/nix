{
  config,
  lib,
  ...
}:
let
  mcpSecrets = lib.concatMap (
    user:
    lib.optionals (
      user.programs.codex.enable || user.programs.claude-code.enable
    ) user.host.hm.dev.agents.mcp.requiredSecrets
  ) (builtins.attrValues config.home-manager.users);
in
{
  imports = [
    ./codex.nix
    ./claude.nix
    ./vikunja.nix
  ];

  config.sops.secrets = lib.genAttrs mcpSecrets (_: { });
}
