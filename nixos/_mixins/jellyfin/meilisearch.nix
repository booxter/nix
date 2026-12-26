{
  config,
  lib,
  pkgs,
  ...
}:
let
  jellyfin = config.host.jellyfin;
  port = 7700;
  url = "http://127.0.0.1:${toString port}";
  masterKeySecret = "meilisearch/masterKey";
in
{
  config = lib.mkIf (jellyfin != null) {
    sops = {
      secrets.${masterKeySecret} = {
        restartUnits = [
          "jellyfin.service"
          "meilisearch.service"
        ];
      };
      templates."jellyfin-meilisearch.env" = {
        owner = "jellyfin";
        group = "jellyfin";
        mode = "0400";
        content = ''
          MEILI_URL=${url}
          MEILI_MASTER_KEY=${config.sops.placeholder.${masterKeySecret}}
        '';
        restartUnits = [ "jellyfin.service" ];
      };
    };

    services.jellyfin.apinix.resources.plugins."974395dbb31d46a2bc86ef9aa5ac04dd" = {
      name = "Meilisearch";
      configurationFile = toString (
        (pkgs.formats.json { }).generate "meilisearch.json" {
          Url = url;
          MatchingStrategy = "all";
        }
      );
    };

    services.meilisearch = {
      enable = true;
      listenAddress = "127.0.0.1";
      listenPort = port;
      masterKeyFile = config.sops.secrets.${masterKeySecret}.path;
      settings.env = "production";
    };

    systemd.services = {
      jellyfin = {
        wants = [ "meilisearch.service" ];
        after = [
          "meilisearch.service"
          "sops-install-secrets.service"
        ];
        serviceConfig.EnvironmentFile = config.sops.templates."jellyfin-meilisearch.env".path;
      };

      meilisearch = {
        wants = [ "sops-install-secrets.service" ];
        after = [ "sops-install-secrets.service" ];
      };
    };
  };
}
