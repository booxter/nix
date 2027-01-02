{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:
let
  portable = import ../../../hm/_mixins/dev/portable.nix { inherit pkgs; };
  home = config.users.users.zoltar.home;
in
{
  system.configurationRevision = lib.mkDefault (inputs.self.rev or inputs.self.dirtyRev);
  environment.etc."workstation-mcp/context.json".source =
    (pkgs.formats.json { }).generate "workstation-context.json"
      {
        revision = config.system.configurationRevision;
        source = "${home}/src";
        scratch = "${home}/scratch";
        instructions = portable.context + ''

          Before editing a checkout, read AGENTS.md at its root and any
          applicable AGENTS.md files between the root and the target file.
        '';
      };
}
