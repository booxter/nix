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
  manifest = (pkgs.formats.json { }).generate "jellyfin-config.json" {
    inherit (cfg) libraries;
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
        LoadCredential = [ "api-key:${cfg.apiKeyFile}" ];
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
