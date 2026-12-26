{
  config,
  fleetInventory,
  lib,
  outputs,
  ...
}:
let
  secrets = config.sops.secrets;
  jellyfinHost = "beast";
  jellyfinLibraries = outputs.nixosConfigurations.${jellyfinHost}.config.host.jellyfin.libraries;
  libraryDirectory =
    name: "${config.host.storage.claims.media.mountPoint}/library/${jellyfinLibraries.${name}.path}";
  arr = {
    hostname = "localhost";
    useSsl = false;
    tags = [ ];
    is4k = false;
    isDefault = true;
    syncEnabled = true;
    preventSearch = false;
    tagRequests = true;
  };
  movies = arr // {
    apiKeyFile = secrets."radarr/apiKey".path;
    port = config.services.radarr.settings.server.port;
    baseUrl = "";
    activeProfileName = "Default HD";
    activeDirectory = libraryDirectory "movies";
    minimumAvailability = "released";
  };
  quota = {
    quotaLimit = 0;
    quotaDays = 7;
  };
in
{
  host.seerr.stateDir = "/data/.state/nixarr/seerr";
  sops.secrets = {
    "seerr/jellyfin/apiKey" = { };
    "seerr/telegram/botToken" = { };
    "seerr/telegram/chatId" = { };
  };

  systemd.services.apinix-seerr = {
    after = [
      "apinix-radarr.service"
      "apinix-sonarr.service"
    ];
    serviceConfig = {
      UMask = "0077";
      ProtectSystem = "strict";
      ProtectHome = true;
      PrivateTmp = true;
      NoNewPrivileges = true;
    };
  };

  services.seerr.apinix = {
    enable = true;
    apiKeyFile = secrets."seerr/apiKey".path;
    settings = {
      main = {
        applicationTitle = "Jellyseerr";
        streamingRegion = "US";
        cacheImages = true;
        enableSpecialEpisodes = true;
        defaultPermissions = [
          "REQUEST"
          "AUTO_APPROVE"
          "REQUEST_ADVANCED"
        ];
        defaultQuotas = {
          movie = quota;
          tv = quota;
        };
      };
      network.apiRequestTimeout = 60000;
      jellyfin = {
        apiKeyFile = secrets."seerr/jellyfin/apiKey".path;
        ip = fleetInventory.webServices.byOwner.${jellyfinHost}.jellyfin.declaration.public.hostName;
        port = 443;
        useSsl = true;
        urlBase = "";
        externalHostname = "";
        jellyfinForgotPasswordUrl = "";
      };
      metadata = {
        tv = "tvdb";
        anime = "tmdb";
      };
      notificationsTelegram = {
        enabled = true;
        embedPoster = true;
        types = [
          "MEDIA_PENDING"
          "MEDIA_APPROVED"
          "MEDIA_AVAILABLE"
          "MEDIA_FAILED"
          "MEDIA_DECLINED"
          "MEDIA_AUTO_APPROVED"
          "ISSUE_CREATED"
          "ISSUE_COMMENT"
          "ISSUE_RESOLVED"
          "ISSUE_REOPENED"
        ];
        options = {
          botAPIFile = secrets."seerr/telegram/botToken".path;
          chatIdFile = secrets."seerr/telegram/chatId".path;
          botUsername = "jseernotifierbot";
          messageThreadId = "";
          sendSilently = true;
        };
      };
    };
    resources = {
      sonarr.Shows = arr // {
        apiKeyFile = secrets."sonarr/apiKey".path;
        port = config.services.sonarr.settings.server.port;
        activeProfileName = "Default HD or Worse";
        activeDirectory = libraryDirectory "shows";
        animeTags = [ ];
        enableSeasonFolders = false;
        monitorNewItems = "all";
      };
      radarr.Movies = movies;
      radarr.Family = movies // {
        activeProfileName = "Family HD";
        activeDirectory = libraryDirectory "family";
        isDefault = false;
      };
      jellyfinLibraries =
        lib.genAttrs
          [
            "anime"
            "attic"
            "docu"
            "family"
            "fruit"
            "movies"
            "shows"
          ]
          (key: {
            inherit (jellyfinLibraries.${key}) name;
            enabled = true;
          });
      jobs = {
        download-sync.schedule = "*/60 * * * * *";
        jellyfin-recently-added-scan.schedule = "0 */15 * * * *";
      };
    };
  };
}
