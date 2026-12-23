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
  # Keep the rendered secret on the SOPS RAM disk, outside its numbered generations.
  monitorConfig =
    if useLiteralPassword then "/var/run/nut-upsmon.conf" else "/run/secrets.d/nut-upsmon.conf";
  installer = import ./install-config.nix {
    inherit pkgs;
    ups = "${server.deviceName}@${siteNetwork.addressFor serverName}";
  };
  installConfig = lib.escapeShellArgs [
    (lib.getExe installer)
    passwordFile
    monitorConfig
  ];
  shutdownDelay = config.host.power.shutdown.delaySeconds;
in
{
  config = lib.mkIf (server != null) {
    environment.systemPackages = [ pkgs.nut ];

    environment.etc."nut/nut.conf".text = ''
      MODE = netclient
    '';

    environment.etc."nut/upsmon.conf".source = monitorConfig;

    sops.secrets.${monitorPasswordSecret} = lib.mkIf (!useLiteralPassword) {
      owner = "root";
      group = "wheel";
      mode = "0400";
    };

    # SOPS installs secrets at mkAfter (1500). A rotation leaves the plist unchanged.
    system.activationScripts.postActivation.text = lib.mkOrder 1600 ''
      ${installConfig} /bin/launchctl kickstart -k system/${config.launchd.daemons.nut-upsmon.serviceConfig.Label}
    '';

    environment.etc."nut/upssched.conf".text = ''
      CMDSCRIPT /etc/nut/upssched-cmd
      PIPEFN /var/lib/nut/upssched.pipe
      LOCKFN /var/lib/nut/upssched.lock

      ${
        if shutdownDelay == null then
          ""
        else
          ''
            AT ONBATT * START-TIMER onbatt ${toString shutdownDelay}
            AT ONLINE * CANCEL-TIMER onbatt
          ''
      }
      AT LOWBATT * EXECUTE lowbatt
    '';

    environment.etc."nut/upssched-cmd".mode = "0755";
    environment.etc."nut/upssched-cmd".text = ''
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

    system.tmpfiles.settings.ups."/var/lib/nut".d = {
      mode = "0700";
      user = "root";
      group = "wheel";
    };

    launchd.daemons.nut-upsmon = {
      command = toString (
        pkgs.writeShellScript "start-upsmon" ''
          set -e
          ${installConfig}
          exec ${pkgs.nut}/sbin/upsmon -D
        ''
      );
      serviceConfig = {
        RunAtLoad = true;
        KeepAlive = true;
        EnvironmentVariables = {
          NUT_CONFPATH = "/etc/nut";
          NUT_STATEPATH = "/var/lib/nut";
          NUT_QUIET_INIT_UPSNOTIFY = "true";
        };
        StandardOutPath = "/var/log/nix-darwin/upsmon.log";
        StandardErrorPath = "/var/log/nix-darwin/upsmon.log";
      };
    };
  };
}
