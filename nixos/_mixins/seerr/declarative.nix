{
  config,
  lib,
  pkgs,
  ...
}:
let
  server = config.services.seerr;
  cfg = server.declarative;
  resources = builtins.fromJSON (builtins.readFile ./resources.json);
  schema = builtins.fromJSON (builtins.readFile ./schema/settings.json);
  package = pkgs.callPackage ./applier { };
  manifest = (pkgs.formats.json { }).generate "seerr-config.json" {
    inherit (cfg) settings secretFiles;
  };
  command = lib.escapeShellArgs [
    (lib.getExe package)
    "--config"
    manifest
    "--url"
    cfg.url
  ];
  marker = "/var/lib/seerr-config/restart-required";
  restart = pkgs.writeShellScript "seerr-config-restart" ''
    if test -e ${marker}; then
      ${pkgs.systemd}/bin/systemctl restart seerr.service
      ${pkgs.coreutils}/bin/rm ${marker}
    fi
  '';
  validSecret =
    path:
    let
      parts = lib.splitString "." path;
      resource = resources.${builtins.head parts} or { };
      field = lib.concatStringsSep "." (lib.drop (if resource ? key then 2 else 1) parts);
    in
    builtins.elem field (resource.secrets or [ ]);
in
{
  options.services.seerr.declarative = {
    enable = lib.mkEnableOption "reconciliation of settings on an initialized Seerr server";
    settings = lib.mkOption (
      (import ./schema/settings-type.nix { inherit lib schema resources; })
      // {
        description = "Seerr settings to own. Omitted or null fields are unmanaged. Collection keys are existing IDs.";
      }
    );
    secretFiles = lib.mkOption {
      type = lib.types.attrsOf (lib.types.strMatching "^/.*");
      default = { };
      description = "Runtime credential files indexed by dotted setting path.";
    };
    interval = lib.mkOption {
      type = lib.types.str;
      default = "15min";
      description = "Interval between settings reconciliation runs.";
    };
    url = lib.mkOption {
      type = lib.types.str;
      default = "http://127.0.0.1:${toString server.port}";
      description = "Origin of the local Seerr server.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = server.enable;
        message = "Seerr settings require services.seerr.enable.";
      }
      {
        assertion = lib.all validSecret (builtins.attrNames cfg.secretFiles);
        message = "Seerr secretFiles contains an unknown credential path.";
      }
    ];
    environment.systemPackages = [
      (pkgs.writeShellScriptBin "seerr-config-preview" ''
        exec ${command} --server-settings ${lib.escapeShellArg "${server.configDir}/settings.json"} --check
      '')
    ];
    systemd.services.seerr-config = {
      description = "Reconcile Seerr settings";
      after = [ "seerr.service" ];
      wants = [ "seerr.service" ];
      wantedBy = [ "multi-user.target" ];
      restartTriggers = [ manifest ];
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${command} --server-settings /run/seerr-config-source/settings.json --restart-marker ${marker}";
        ExecStartPost = "+${restart}";
        User = "seerr";
        DynamicUser = true;
        StateDirectory = "seerr-config";
        StateDirectoryMode = "0700";
        BindReadOnlyPaths = [ "${server.configDir}:/run/seerr-config-source" ];
        LoadCredential = lib.mapAttrsToList (name: path: "${name}:${path}") cfg.secretFiles;
        UMask = "0077";
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        NoNewPrivileges = true;
      };
    };
    systemd.timers.seerr-config = {
      wantedBy = [ "timers.target" ];
      timerConfig.OnUnitInactiveSec = cfg.interval;
    };
  };
}
