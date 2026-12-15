{
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  model = import ./model.nix { inherit config; };
  inherit (model) cfg;
  lidarr = cfg.plugins.lidarr;
  package = pkgs.callPackage ./package { };
  settings = pkgs.writeText "aurral-config.json" (
    builtins.toJSON {
      inherit (cfg) settings libraryRoots;
      downloadFolderPath = model.flowDir;
      inherit (lidarr) enabled priority;
      lidarr = lidarr.settings;
      lidarrUrl = "http://127.0.0.1:${toString config.services.lidarr.settings.server.port}";
    }
  );
in
{
  config = lib.mkIf (cfg != null) {
    sops.secrets = {
      "aurral/apiKey".restartUnits = [ "aurral.service" ];
      "aurral/ticketmasterApiKey".restartUnits = [ "aurral-config.service" ];
      "lidarr/apiKey".restartUnits = [ "aurral-config.service" ];
    };
    sops.templates."aurral.env" = {
      content = ''
        AURRAL_API_KEY=${config.sops.placeholder."aurral/apiKey"}
      '';
      restartUnits = [ "aurral.service" ];
    };

    systemd.services.aurral.serviceConfig.EnvironmentFile = [
      config.sops.templates."aurral.env".path
    ];
    systemd.services.aurral-config = {
      description = "Reconcile Aurral settings, music libraries and Lidarr";
      wantedBy = [ "multi-user.target" ];
      requires = [ "aurral.service" ];
      partOf = [ "aurral.service" ];
      after = [
        "aurral.service"
        "sops-install-secrets.service"
      ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        DynamicUser = true;
        LoadCredential = [
          "api-key:${config.sops.secrets."aurral/apiKey".path}"
          "ticketmaster:${config.sops.secrets."aurral/ticketmasterApiKey".path}"
          "lidarr:${config.sops.secrets."lidarr/apiKey".path}"
        ];
        ExecStart = utils.escapeSystemdExecArgs [
          (lib.getExe package)
          "--url"
          "http://127.0.0.1:${toString model.port}/api/"
          "--config"
          settings
        ];
        TimeoutStartSec = "5min";
        NoNewPrivileges = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        RestrictAddressFamilies = [ "AF_INET" ];
        IPAddressAllow = "localhost";
        IPAddressDeny = "any";
      };
    };
  };
}
