{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.shelfmark.declarative;
  schema = builtins.fromJSON (builtins.readFile ./schema.json);
  settingsSchema = import ../../../lib/settings-schema.nix {
    inherit lib;
    description = "Shelfmark setting. Null leaves it unmanaged.";
  };
  configuration = (pkgs.formats.json { }).generate "shelfmark-config.json" {
    inherit (cfg) settings secretFiles;
  };
  marker = "/var/lib/shelfmark-config/restart-required";
  fields = lib.concatLists (
    lib.mapAttrsToList (
      tab: values:
      lib.mapAttrsToList (key: _: {
        inherit tab key;
        schema = schema.properties.${tab}.properties.${key};
      }) values
    ) cfg.settings
  );
in
{
  options.services.shelfmark.declarative = {
    enable = lib.mkEnableOption "declarative Shelfmark settings reconciliation";
    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.callPackage ./applier { };
      description = "Shelfmark settings applier.";
    };
    apiKeyFile = lib.mkOption {
      type = lib.types.strMatching "^/.*";
      description = "Runtime file holding the SHELFMARK_API_KEY configured on the server.";
    };
    settings = lib.mkOption {
      type = settingsSchema.convert schema;
      default = { };
      apply = settingsSchema.pruneNulls;
      description = "Managed settings by tab and upstream key. Omitted or null settings remain unmanaged.";
    };
    secretFiles = lib.mkOption {
      type = with lib.types; attrsOf (attrsOf (strMatching "^/.*"));
      default = { };
      description = ''
        Runtime secret files by tab and key. Strings use plaintext; structured
        settings use JSON. Secret values must not be placed in settings.
      '';
    };
    interval = lib.mkOption {
      type = lib.types.str;
      default = "15min";
      description = "Time between reconciliation runs.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = config.services.shelfmark.enable;
        message = "Declarative Shelfmark settings require the Shelfmark service.";
      }
      {
        assertion = config.services.shelfmark.package.version == schema.x-shelfmark-version;
        message = "Regenerate Shelfmark settings with nix run .#update-shelfmark-schema.";
      }
    ]
    ++ map (field: {
      assertion = !(field.schema.x-shelfmark-secret or false);
      message = "Use services.shelfmark.declarative.secretFiles for ${field.tab}.${field.key}.";
    }) fields;

    systemd.services.shelfmark-config = {
      description = "Reconcile Shelfmark settings";
      wants = [ "shelfmark.service" ];
      after = [ "shelfmark.service" ];
      wantedBy = [ "multi-user.target" ];
      restartTriggers = [ configuration ];
      serviceConfig = {
        Type = "oneshot";
        StateDirectory = "shelfmark-config";
        StateDirectoryMode = "0700";
        UMask = "0077";
        LoadCredential = [ "api-key:${cfg.apiKeyFile}" ];
        ExecStart = ''
          ${lib.getExe cfg.package} --config ${configuration} \
            --url http://${config.services.shelfmark.environment.FLASK_HOST}:${config.services.shelfmark.environment.FLASK_PORT} \
            --api-key-file %d/api-key --restart-marker ${marker}
        '';
        TimeoutStartSec = "6min";
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        NoNewPrivileges = true;
      };
      # Restart only after successful reconciliation. The marker survives a
      # failed run so a retry cannot lose a previously required restart.
      postStart = ''
        if test -e ${marker}; then
          ${pkgs.systemd}/bin/systemctl restart shelfmark.service
          rm ${marker}
        fi
      '';
    };
    systemd.timers.shelfmark-config = {
      wantedBy = [ "timers.target" ];
      timerConfig.OnUnitInactiveSec = cfg.interval;
    };
  };
}
