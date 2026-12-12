{
  config,
  lib,
  pkgs,
  ...
}:
let
  inherit (lib) types mkOption;
  server = config.services.bazarr;
  cfg = server.declarative;
  schema = builtins.fromJSON (builtins.readFile ./schema.json);
  converter = import ../../../lib/settings-schema.nix {
    inherit lib;
    description = "Bazarr setting.";
  };
  optional =
    type:
    mkOption {
      type = types.nullOr type;
      default = null;
    };
  flag = mkOption {
    type = types.enum [
      "True"
      "False"
    ];
    default = "False";
  };
  item = types.submodule {
    options = {
      id = mkOption { type = types.ints.positive; };
      language = mkOption { type = types.nonEmptyStr; };
      audio_exclude = flag;
      audio_only_include = flag;
      forced = flag;
      hi = mkOption {
        type = types.enum [
          "True"
          "False"
          "Excluded"
        ];
        default = "False";
      };
    };
  };
  profile = types.submodule {
    options = {
      items = optional (types.nonEmptyListOf item);
      cutoff = optional types.ints.positive;
      originalFormat = optional (
        types.enum [
          0
          1
        ]
      );
      tag = optional types.str;
      mustContain = optional (types.listOf types.str);
      mustNotContain = optional (types.listOf types.str);
    };
  };
  credentials = lib.mapAttrsToListRecursive (path: file: {
    name = lib.concatStringsSep "." path;
    inherit file;
  }) cfg.secretFiles;
  manifest = (pkgs.formats.json { }).generate "bazarr-config.json" (
    converter.pruneNulls {
      inherit (cfg)
        settings
        languages
        profiles
        defaults
        notifications
        secretFiles
        ;
    }
  );
  package = pkgs.callPackage ./package { };
  command = lib.escapeShellArgs [
    (lib.getExe' package "bazarr-config")
    "--url"
    "http://127.0.0.1:${toString server.settings.general.port}"
    "--yaml"
    "${server.dataDir}/config/config.yaml"
    "--config"
    manifest
  ];
  reader =
    action: flag:
    pkgs.writeShellScriptBin "bazarr-config-${action}" ''
      exec ${command} ${flag}
    '';
in
{
  options.services.bazarr.declarative = {
    enable = lib.mkEnableOption "Bazarr API reconciliation";
    settings = mkOption {
      type = converter.partialObject (lib.mapAttrs (_: converter.option) schema.properties);
      default = { };
      apply = converter.pruneNulls;
    };
    secretFiles = mkOption {
      type = types.attrsOf (types.attrsOf (types.strMatching "^/.*"));
      default = { };
    };
    languages = optional (types.nonEmptyListOf types.nonEmptyStr);
    profiles = mkOption {
      type = types.attrsOf profile;
      default = { };
    };
    defaults = mkOption {
      type = converter.partialObject {
        serie = optional types.nonEmptyStr;
        movie = optional types.nonEmptyStr;
      };
      default = { };
    };
    notifications = mkOption {
      type = types.attrsOf types.bool;
      default = { };
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = server.enable && server.package.version == schema.version;
        message = "Enable Bazarr and refresh its schema with nix run .#update-bazarr-schema.";
      }
      {
        assertion = lib.all (entry: builtins.elem entry.name schema.secrets) credentials;
        message = "Unknown Bazarr credential in secretFiles.";
      }
    ];
    environment.systemPackages = [
      (reader "preview" "--check")
      (reader "export" "--export")
    ];
    systemd.services.bazarr-config = {
      description = "Reconcile Bazarr settings and language profiles";
      after = [ "bazarr.service" ];
      requires = [ "bazarr.service" ];
      wantedBy = [ "multi-user.target" ];
      serviceConfig = {
        Type = "oneshot";
        User = server.user;
        Group = server.group;
        LoadCredential = map (entry: "${entry.name}:${entry.file}") credentials;
        ExecStart = command;
        Restart = "on-failure";
        RestartSec = "30s";
      };
    };
    systemd.timers.bazarr-config = {
      wantedBy = [ "timers.target" ];
      timerConfig.OnUnitInactiveSec = "15min";
    };
  };
}
