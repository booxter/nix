{
  config,
  lib,
  pkgs,
  ...
}:
let
  guards = config.host.maintenance.guards;
  tools = pkgs.callPackage ../auto-upgrade/package {
    atomicFileWrites = pkgs.atomic-file-writes;
  };
  guardConfig = (pkgs.formats.json { }).generate "maintenance-guards.json" {
    guards = builtins.attrValues guards;
  };
  waitForGuards = pkgs.writeShellScript "wait-for-maintenance" ''
    exec ${lib.getExe tools} wait-for-guards --config ${guardConfig}
  '';
in
{
  options.host.maintenance.guards = lib.mkOption {
    type = with lib.types; attrsOf (nonEmptyListOf nonEmptyStr);
    default = { };
    internal = true;
    description = "Single checks returning 0 when ready, 75 while busy, or another status on failure.";
  };

  # Deploy checks the candidate's guards before handing it to nh for activation.
  config.system.systemBuilderCommands = lib.mkIf (guards != { }) ''
    ln -s ${waitForGuards} "$out/wait-for-maintenance"
  '';

  # Callers have already waited. Veto a switch if work resumed in the meantime.
  config.system.preSwitchChecks.maintenance = lib.mkIf (guards != { }) ''
    if [[ $2 == switch ]]; then
      ${lib.concatMapStringsSep "\n" lib.escapeShellArgs (builtins.attrValues guards)}
    fi
  '';
}
