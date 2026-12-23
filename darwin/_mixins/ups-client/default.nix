{
  config,
  fleetInventory,
  lib,
  pkgs,
  ...
}:
let
  serverName = fleetInventory.ups.clients.${config.networking.hostName} or null;
  server = if serverName == null then null else fleetInventory.ups.servers.${serverName};
  siteNetwork = import ../../../common/_lib/site-network.nix { inherit config; };
  monitorName = if serverName == null then "" else serverName;
  monitorPasswordSecret = "nut/monitors/${monitorName}/password";
  useLiteralPassword =
    server != null
    && import ../../../common/_mixins/ups/uses-literal-credentials.nix {
      clientRealm = config.host.realm;
      serverRealm = fleetInventory.hosts.${serverName}.realm;
    };
  passwordFile =
    if useLiteralPassword then
      pkgs.writeText "upsclient.pass" "upsslave123"
    else
      config.sops.secrets.${monitorPasswordSecret}.path;
  shutdownDelay = config.host.power.shutdown.delaySeconds;
in
{
  config = lib.mkIf (server != null) {
    # UID 536 is already assigned to the LAN/WAN accounting service.
    ids.uids.nutmon = lib.mkForce 539;
    ids.gids.nutmon = lib.mkForce 539;

    sops.secrets.${monitorPasswordSecret} = lib.mkIf (!useLiteralPassword) {
      owner = "root";
      group = "wheel";
      mode = "0400";
    };

    power.ups = {
      enable = true;
      mode = "netclient";
      upsmon = {
        monitor.${monitorName} = {
          system = "${server.deviceName}@${siteNetwork.addressFor serverName}";
          user = "upsslave";
          inherit passwordFile;
          type = "slave";
        };
        settings.NOTIFYFLAG = [
          [
            "ONBATT"
            "SYSLOG+EXEC"
          ]
          [
            "ONLINE"
            "SYSLOG+EXEC"
          ]
          [
            "LOWBATT"
            "SYSLOG+EXEC"
          ]
        ];
      };
      schedulerRules = "${pkgs.writeText "upssched.conf" ''
        CMDSCRIPT /etc/nut/upssched-cmd
        PIPEFN /var/lib/nut/upssched.pipe
        LOCKFN /var/lib/nut/upssched.lock
        ${lib.optionalString (shutdownDelay != null) ''
          AT ONBATT * START-TIMER onbatt ${toString shutdownDelay}
          AT ONLINE * CANCEL-TIMER onbatt
        ''}
        AT LOWBATT * EXECUTE lowbatt
      ''}";
    };

    environment.etc."nut/upssched-cmd" = {
      mode = "0755";
      text = ''
        #!/bin/sh
        case "$1" in
          onbatt)
            /sbin/shutdown -h now "UPS on battery"
            ;;
          lowbatt)
            /sbin/shutdown -h now "UPS battery low"
            ;;
          *)
            exit 0
            ;;
        esac
      '';
    };

    launchd.daemons.upsmon = {
      environment.NUT_QUIET_INIT_UPSNOTIFY = "true";
      serviceConfig = {
        StandardOutPath = "/var/log/nix-darwin/upsmon.log";
        StandardErrorPath = "/var/log/nix-darwin/upsmon.log";
      };
    };
  };
}
