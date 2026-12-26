{
  config,
  inputs,
  lib,
  ...
}:
let
  cfg = config.host.jellyfin;
  absolutePath = lib.types.strMatching "^/.*";
  libraryModule =
    { name, ... }:
    {
      options = {
        name = lib.mkOption {
          type = lib.types.nonEmptyStr;
          default = name;
          description = "Jellyfin display name for the library.";
        };
        path = lib.mkOption {
          type = lib.types.nonEmptyStr;
          default = name;
          description = "Directory below the media resource's library root.";
        };
        kind = lib.mkOption {
          type = lib.types.enum [
            "movies"
            "series"
            "music"
          ];
          description = "Media kind determining Jellyfin collection and provider policy.";
        };
        audience = lib.mkOption {
          type = lib.types.enum [
            "general"
            "adult"
          ];
          default = "general";
        };
        metadataPolicy = lib.mkOption {
          type = lib.types.enum [
            "default"
            "tmdb-first"
          ];
          default = "default";
        };
      };
    };
in
{
  imports = [
    ./assertions.nix
    ./backups.nix
    inputs.apinix.nixosModules.default
    ./maintenance.nix
    ./media.nix
    ./meilisearch.nix
    ./observability.nix
    ./service.nix
    ./web.nix
  ];

  options.host.jellyfin = lib.mkOption {
    type = lib.types.nullOr (
      lib.types.submodule {
        options = {
          media = {
            provider = lib.mkOption {
              type = lib.types.nonEmptyStr;
              default = config.networking.hostName;
              description = "Host providing Jellyfin's media storage resource.";
            };

            resource = lib.mkOption {
              type = lib.types.nonEmptyStr;
              default = "media";
              description = "Storage resource containing Jellyfin's media tree.";
            };

            mountPoint = lib.mkOption {
              type = absolutePath;
              default = "/media";
              description = "Stable path presented to Jellyfin and its consumers.";
            };
          };

          libraries = lib.mkOption {
            type = lib.types.attrsOf (lib.types.submodule libraryModule);
            default = { };
            description = "Media libraries consumed by this Jellyfin installation.";
          };

          backups.stagingDirectory = lib.mkOption {
            type = with lib.types; nullOr absolutePath;
            default = null;
            description = "Directory where Jellyfin backup archives are staged for Restic.";
          };
        };
      }
    );
    default = null;
    description = "Jellyfin media server configuration.";
  };

  config = lib.mkIf (cfg != null) {
    services.jellyfin.apinix = {
      enable = true;
      apiKeyFile = config.sops.secrets."jellyfin/apiKey".path;
    };
    systemd.services.apinix-jellyfin = {
      wants = [ "sops-install-secrets.service" ];
      after = [ "sops-install-secrets.service" ];
      serviceConfig = {
        Restart = "on-failure";
        RestartSec = "30s";
      };
    };
    systemd.timers.apinix-jellyfin = {
      wantedBy = [ "timers.target" ];
      timerConfig.OnUnitInactiveSec = "15min";
    };

    host.autoUpgrade.claims.jellyfin.reboot = {
      cadence = "weekly";
      weekday = "Sat";
    };
  };
}
