{
  config,
  lib,
  sabnzbdModel,
  ...
}:
let
  library = "${config.host.storage.claims.media.mountPoint}/library";
  lists = import ./radarr-lists.nix { inherit lib library; };
  folders = names: lib.genAttrs (map (name: "${library}/${name}") names) (_: { });
  localUrl = name: "http://localhost:${toString config.services.${name}.settings.server.port}";
  apiKeyFile = name: config.sops.secrets."${name}/apiKey".path;

  manager =
    name: categoryKey: policy:
    let
      client = implementation: port: category: {
        inherit implementation;
        enable = true;
        priority = 1;
        removeCompletedDownloads = implementation == "Sabnzbd";
        removeFailedDownloads = true;
        fields = {
          inherit port;
          host = "localhost";
          useSsl = false;
          ${categoryKey} = category;
        };
      };
    in
    lib.recursiveUpdate {
      enable = true;
      settings = {
        downloadclient = {
          enableCompletedDownloadHandling = true;
          autoRedownloadFailed = true;
          autoRedownloadFailedFromInteractiveSearch = true;
        };
        indexer.rssSyncInterval = if name == "radarr" then 30 else 15;
        mediamanagement = {
          # Lidarr rewrites audio tags. Keep its library independent of seeded files.
          copyUsingHardlinks = name != "lidarr";
          importExtraFiles = false;
          minimumFreeSpaceWhenImporting = 100;
        };
        naming.replaceIllegalCharacters = true;
      };
      resources = {
        downloadclient = {
          SABnzbd =
            client "Sabnzbd" sabnzbdModel.port config.host.downloads.routes."${name}-usenet".category
            // {
              secretFiles.apiKey = apiKeyFile "sabnzbd";
            };
          Transmission = client "Transmission" config.services.transmission.settings.rpc-port name;
        };
        notification."Emby / Jellyfin" = {
          implementation = "MediaBrowser";
          secretFiles.apiKey = apiKeyFile "jellyfin";
          onGrab = true;
          onUpgrade = true;
          onRename = true;
          fields = {
            host = "jf.ihar.dev";
            port = 443;
            useSsl = true;
            notify = false;
            updateLibrary = true;
          };
        }
        // (
          if name == "lidarr" then
            {
              onReleaseImport = true;
              onTrackRetag = true;
            }
          else
            { onDownload = true; }
        );
      };
    } policy;

  episode = "{Series TitleYear} - S{season:00}E{episode:00}";
  details =
    "{Episode CleanTitle:90} {[Custom Formats]}{[Quality Full]}"
    + "{[Mediainfo AudioCodec}{ Mediainfo AudioChannels]}";
  title = "${details}{[MediaInfo VideoDynamicRangeType]}{[Mediainfo VideoCodec]}{-Release Group}";
  album = "{Album Title} ({Release Year})";
  track = "{Artist Name} - {Album Title} - {track:00} - {Track Title}";
in
{
  imports = [ (import ./radarr-movie-profiles.nix { root = "${library}/family"; }) ];

  apinix.reconcileInterval = "15min";

  services.radarr.apinix = manager "radarr" "movieCategory" {
    resources.importlist = lists;
    resources.tag = lib.genAttrs (lib.concatMap (list: list.tagNames) (builtins.attrValues lists)) (
      _: { }
    );
    settings.naming = {
      renameMovies = true;
      colonReplacementFormat = "smart";
      standardMovieFormat = "{Movie Title} ({Release Year}) {Quality Full} [tmdbid-{Tmdbid}]";
      movieFolderFormat = "{Movie Title} ({Release Year}) [tmdbid-{Tmdbid}]";
    };
    resources.rootfolder = folders [
      "movies"
      "xxx"
      "docu"
      "anime"
      "family"
      "attic"
      "standup"
    ];
  };

  services.sonarr.apinix = manager "sonarr" "tvCategory" {
    # API v5 replaces notifications with connections.
    apiVersion = 3;
    settings.naming = {
      renameEpisodes = true;
      colonReplacementFormat = 4;
      multiEpisodeStyle = 5;
      standardEpisodeFormat = "${episode} - ${title}";
      dailyEpisodeFormat = "{Series TitleYear} - {Air-Date} - ${title}";
      animeEpisodeFormat =
        "${episode} - {absolute:000} - ${details}"
        + "{MediaInfo AudioLanguages}{[MediaInfo VideoDynamicRangeType]}"
        + "[{Mediainfo VideoCodec }{MediaInfo VideoBitDepth}bit]{-Release Group}";
      seriesFolderFormat = "{Series TitleYear} [tvdbid-{TvdbId}]";
      seasonFolderFormat = "Season {season:00}";
      specialsFolderFormat = "Specials";
    };
    resources.rootfolder = folders [
      "shows"
      "fruitsies"
    ];
  };

  services.lidarr.apinix = manager "lidarr" "musicCategory" {
    settings = {
      metadataprovider = {
        writeAudioTags = "sync";
        scrubAudioTags = true;
      };
      mediamanagement.allowFingerprinting = "newFiles";
      naming = {
        renameTracks = true;
        standardTrackFormat = "${album}/${track}";
        multiDiscTrackFormat = "${album}/{Medium Format} {medium:00}/${track}";
        artistFolderFormat = "{Artist Name}";
      };
    };
    resources.rootfolder."${library}/music" = {
      name = "music";
      defaultMonitorOption = "all";
      defaultNewItemMonitorOption = "all";
    };
  };

  sops.secrets."prowlarr/indexers" = { };

  # Prowlarr owns the downstream indexers through full sync.
  services.prowlarr.apinix = {
    enable = true;
    resourceFiles.indexer = {
      path = config.sops.secrets."prowlarr/indexers".path;
      format = "json";
    };
    resources = {
      tag.flaresolverr = { };
      indexerproxy.FlareSolverr = {
        implementation = "FlareSolverr";
        tagNames = [ "flaresolverr" ];
        fields = {
          host = "http://localhost:${toString config.services.flaresolverr.port}/";
          requestTimeout = 60;
        };
      };
      appprofile.Standard = {
        enableRss = true;
        enableAutomaticSearch = true;
        enableInteractiveSearch = true;
      };
      applications = lib.genAttrs [ "Radarr" "Sonarr" "Lidarr" ] (
        implementation:
        let
          name = lib.toLower implementation;
        in
        {
          inherit implementation;
          syncLevel = "fullSync";
          secretFiles.apiKey = apiKeyFile name;
          fields = {
            prowlarrUrl = localUrl "prowlarr";
            baseUrl = localUrl name;
          };
        }
      );
    };
  };
}
