{ config, ... }:
let
  manager = name: {
    ip = "127.0.0.1";
    port = config.services.${name}.settings.server.port;
    ssl = false;
    only_monitored = false;
  };
  subtitle = id: language: { inherit id language; };
in
{
  sops.secrets = {
    "bazarr/opensubtitlescom/username" = { };
    "bazarr/opensubtitlescom/password" = { };
  };

  host.bazarr = {
    enable = true;
    stateDir = "/data/.state/nixarr/bazarr";
  };

  services.bazarr.declarative = {
    enable = true;
    settings = {
      general = {
        use_sonarr = true;
        use_radarr = true;
        use_embedded_subs = true;
        enabled_providers = [ "opensubtitlescom" ];
        minimum_score = 90;
        minimum_score_movie = 70;
        upgrade_subs = true;
        serie_default_enabled = true;
        movie_default_enabled = true;
      };
      sonarr = manager "sonarr";
      radarr = manager "radarr";
    };
    secretFiles = {
      opensubtitlescom = {
        username = config.sops.secrets."bazarr/opensubtitlescom/username".path;
        password = config.sops.secrets."bazarr/opensubtitlescom/password".path;
      };
      sonarr.apikey = config.sops.secrets."sonarr/apiKey".path;
      radarr.apikey = config.sops.secrets."radarr/apiKey".path;
    };

    languages = [
      "cs"
      "en"
      "pl"
      "ru"
    ];
    profiles.Default = {
      # Item IDs are stable references for Bazarr's cutoff, independent of order.
      items = [
        (subtitle 1 "en")
        ((subtitle 2 "ru") // { audio_exclude = "True"; })
        (subtitle 4 "pl")
        (subtitle 5 "cs")
      ];
      originalFormat = 0;
    };
    defaults = {
      serie = "Default";
      movie = "Default";
    };
  };
}
