{
  config,
  lib,
  ...
}:
let
  servers = config.host.attic.realmServers;
in
{
  config = lib.mkIf (servers != { }) {
    host.autoUpgrade.requiredHosts = builtins.attrNames servers;
  };
}
