{
  config,
  lib,
  pkgs,
  utils,
  watchstateModel,
  ...
}:
let
  inherit (watchstateModel) cfg tools localUrl;
  settings = pkgs.writeText "watchstate.json" (
    builtins.toJSON {
      watchstate = "${localUrl}/v1/api/";
      jellyfin = config.host.web.services.jellyfin.upstream;
      inherit (cfg) settings backendUrl;
    }
  );
in
{
  config = lib.mkIf (cfg != null) {
    sops.secrets = lib.genAttrs [ "watchstate/backends" "watchstate/jellyfinApiKey" ] (_: {
      restartUnits = [ "watchstate-config.service" ];
    });

    systemd.services.watchstate-config = {
      description = "Reconcile WatchState Jellyfin backends";
      wantedBy = [ "multi-user.target" ];
      requires = [ "podman-watchstate.service" ];
      partOf = [ "podman-watchstate.service" ];
      after = [
        "podman-watchstate.service"
        "jellyfin-config.service"
        "jellyfin.service"
      ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        DynamicUser = true;
        LoadCredential = map (name: "${name}:${config.sops.secrets."watchstate/${name}".path}") [
          "apiKey"
          "jellyfinApiKey"
          "backends"
        ];
        ExecStart = utils.escapeSystemdExecArgs [
          (lib.getExe' tools "watchstate-config")
          settings
        ];
        TimeoutStartSec = "5min";
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        RestrictAddressFamilies = [ "AF_INET" ];
        # Podman translates the published loopback port before systemd filters packets.
        IPAddressAllow = [
          "localhost"
          "10.88.0.0/16"
        ];
        IPAddressDeny = "any";
      };
    };
  };
}
