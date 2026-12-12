{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.jellyfin.declarative;
  types = import ./schema/types.nix { inherit lib; };
  resources = builtins.fromJSON (builtins.readFile ./resources.json);
  package = pkgs.callPackage ./applier { };
  credential = name: "password-${builtins.hashString "sha256" name}";
  manifest = (pkgs.formats.json { }).generate "jellyfin-config.json" {
    inherit (cfg) libraries plugins;
    users = lib.mapAttrs (name: user: user // { passwordFile = credential name; }) cfg.users;
    settings = lib.mapAttrs' (name: lib.nameValuePair resources.${name}.path) (
      lib.filterAttrs (_: value: value != { }) cfg.settings
    );
  };
  command = "${lib.getExe package} --config ${manifest}";
in
{
  options.services.jellyfin.declarative = {
    enable = lib.mkEnableOption "declarative configuration of an initialized Jellyfin server";
    apiKeyFile = lib.mkOption { type = lib.types.strMatching "^/.*"; };
    inherit (types) settings;
    plugins = lib.mkOption {
      type = lib.types.listOf (
        lib.types.submodule {
          options = {
            name = lib.mkOption { type = lib.types.nonEmptyStr; };
            id = lib.mkOption { type = lib.types.str; };
            configuration = lib.mkOption {
              type = lib.types.attrsOf (pkgs.formats.json { }).type;
              default = { };
            };
          };
        }
      );
      default = [ ];
    };
    users = lib.mkOption {
      type = lib.types.attrsOf (
        lib.types.submodule {
          options = {
            passwordFile = lib.mkOption { type = lib.types.strMatching "^/.*"; };
            policy = lib.mkOption {
              type = types.model "UserPolicy";
              default = { };
            };
            configuration = lib.mkOption {
              type = types.model "UserConfiguration";
              default = { };
            };
          };
        }
      );
      default = { };
      apply = types.pruneNulls;
      description = "Accounts to manage. EnabledFolders and OrderedViews take library names. Passwords apply only at creation.";
    };
    libraries = lib.mkOption {
      type = lib.types.listOf (
        lib.types.submodule {
          options = {
            name = lib.mkOption { type = lib.types.nonEmptyStr; };
            collectionType = lib.mkOption { type = types.model "CollectionTypeOptions"; };
            libraryOptions = lib.mkOption { type = types.model "LibraryOptions"; };
          };
        }
      );
      default = [ ];
      apply = types.pruneNulls;
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = [
      (pkgs.writeShellScriptBin "jellyfin-config-preview" ''
        exec ${command} --api-key ${lib.escapeShellArg cfg.apiKeyFile} --check
      '')
    ];
    systemd.services.jellyfin-config = {
      description = "Reconcile Jellyfin configuration";
      after = [ "jellyfin.service" ];
      wants = [ "jellyfin.service" ];
      wantedBy = [ "multi-user.target" ];
      serviceConfig = {
        Type = "oneshot";
        DynamicUser = true;
        LoadCredential = [
          "api-key:${cfg.apiKeyFile}"
        ]
        ++ lib.mapAttrsToList (name: user: "${credential name}:${user.passwordFile}") cfg.users;
        ExecStart = "${command} --api-key %d/api-key";
        Restart = "on-failure";
        RestartSec = "30s";
      };
    };
    systemd.timers.jellyfin-config = {
      wantedBy = [ "timers.target" ];
      timerConfig.OnUnitInactiveSec = "15min";
    };
  };
}
