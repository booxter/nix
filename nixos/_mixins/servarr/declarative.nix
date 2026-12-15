{ name }:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  server = config.services.${name};
  cfg = server.declarative;
  unit = "${name}-config";
  schemaFile = ./schema + "/${name}.json";
  schema = builtins.fromJSON (builtins.readFile schemaFile);
  options = import ./schema/types.nix { inherit lib schema; };
  package = pkgs.callPackage ./applier { };
  manifest = (pkgs.formats.json { }).generate "${unit}.json" (
    {
      inherit (cfg) settings resources resourceFiles;
    }
    // lib.optionalAttrs (name == "radarr") { inherit (cfg) movieProfiles; }
  );
  credentials = lib.unique (
    lib.concatMap (
      entries:
      lib.concatMap (resource: builtins.attrValues (resource.secretFiles or { })) (
        builtins.attrValues entries
      )
    ) (builtins.attrValues cfg.resources)
    ++ builtins.attrValues cfg.resourceFiles
  );
  command = lib.escapeShellArgs [
    (lib.getExe package)
    "--url"
    "http://127.0.0.1:${toString server.settings.server.port}"
    "--schema"
    schemaFile
    "--config"
    manifest
    "--state"
    "/var/lib/${unit}/credentials.json"
  ];
  reader =
    action: flag:
    pkgs.writeShellScriptBin "${unit}-${action}" ''
      exec ${command} --api-key ${lib.escapeShellArg cfg.apiKeyFile} ${flag}
    '';
in
{
  options.services.${name}.declarative = {
    enable = lib.mkEnableOption "declarative settings for ${name}";
    apiKeyFile = lib.mkOption { type = lib.types.strMatching "^/.*"; };
    resourceFiles = lib.mkOption {
      type = lib.types.attrsOf (lib.types.strMatching "^/.*");
      default = { };
      description = ''
        Private JSON collections keyed by resource type. Each file maps names
        to resource settings, with credential values in secretValues.
      '';
    };
    inherit (options) settings resources;
  }
  // lib.optionalAttrs (name == "radarr") {
    movieProfiles = lib.mkOption {
      type = lib.types.nullOr (
        lib.types.submodule {
          options = {
            root = lib.mkOption { type = lib.types.strMatching "^/.*"; };
            variants = lib.mkOption { type = lib.types.attrsOf lib.types.nonEmptyStr; };
          };
        }
      );
      default = null;
      description = "Profile pairs to switch when movies enter or leave this root.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = server.enable && server.package.version == schema.version;
        message = "Enable ${name} and refresh its schema with nix run .#update-servarr-schemas.";
      }
      {
        assertion = lib.all (
          route: schema.resources ? ${route} && !lib.hasPrefix "config/" route && !(cfg.resources ? ${route})
        ) (builtins.attrNames cfg.resourceFiles);
        message = "${name} resourceFiles must use supported collections absent from resources.";
      }
    ];
    environment.systemPackages = [
      (reader "preview" "--check")
      (reader "export" "--export")
    ];
    systemd.services.${unit} = {
      description = "Reconcile ${name} settings";
      after = [ "${name}.service" ];
      requires = [ "${name}.service" ];
      wantedBy = [ "multi-user.target" ];
      serviceConfig = {
        Type = "oneshot";
        DynamicUser = true;
        StateDirectory = unit;
        StateDirectoryMode = "0700";
        UMask = "0077";
        LoadCredential = [
          "api-key:${cfg.apiKeyFile}"
        ]
        ++ map (path: "${builtins.hashString "sha256" path}:${path}") credentials;
        ExecStart = "${command} --api-key %d/api-key";
        Restart = "on-failure";
        RestartSec = "30s";
      };
    };
    systemd.timers.${unit} = {
      wantedBy = [ "timers.target" ];
      timerConfig.OnUnitInactiveSec = "15min";
    };
  };
}
