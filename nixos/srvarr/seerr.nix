{
  config,
  fleetInventory,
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
        # Request, auto-approve, and advanced request options.
        defaultPermissions = 8352;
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
        types = 4062;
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
      jellyfinLibraries = {
        "0c41907140d802bb58430fed7e2cd79e".enabled = true; # Anime
        "bf421aec7d5cf9bd006e9e3a694465b7".enabled = true; # Attic
        "550bb0ea1221a6ff8ab072d02562d2f7".enabled = true; # Docu
        "3bcbbbf26f53673c3ec077525d9140b7".enabled = true; # Family
        "011a3c3709d0bbd6ab8bbb7a1e4d478d".enabled = true; # Fruit
        "f137a2dd21bbc1b99aa5c0f6bf02a805".enabled = true; # Movies
        "a656b907eb3a73532e40e44b968d0225".enabled = true; # Shows
      };
      jobs = {
        download-sync.schedule = "*/60 * * * * *";
        jellyfin-recently-added-scan.schedule = "0 */15 * * * *";
      };
    };
  };
}
