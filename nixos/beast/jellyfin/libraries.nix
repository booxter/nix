{
  config,
  lib,
  ...
}:
let
  model = import ./model.nix { inherit config lib; };
  libraryRoot = "${config.host.jellyfin.media.mountPoint}/library";
  getLibraryOptions =
    {
      path,
      kind,
      typeOptions,
      root ? libraryRoot,
    }:
    {
      PathInfos = [ { Path = "${root}/${path}"; } ];
      TypeOptions = typeOptions;
      AutomaticallyAddToCollection = true;
      EnableChapterImageExtraction = true;
      # Generate these on demand or via dedicated jobs, not during scans.
      ExtractChapterImagesDuringLibraryScan = false;
      ExtractTrickplayImagesDuringLibraryScan = false;
      EnableEmbeddedEpisodeInfos = true;
      EnableEmbeddedExtrasTitles = true;
      EnableTrickplayImageExtraction = true;
      SaveTrickplayWithMedia = true;
      MetadataSavers = [ "Nfo" ];
      SaveLocalMetadata = true;
      AutomaticRefreshIntervalDays = 14;
      EnableRealtimeMonitor = true;
    }
    // lib.optionalAttrs (kind == "music") {
      SaveLyricsWithMedia = false;
      UseCustomTagDelimiters = true;
      CustomTagDelimiters = [ ";" ];
      DelimiterWhitelist = [ ];
    };
in
{
  services.jellyfin.apinix.resources.libraries = builtins.listToAttrs (
    map (
      library:
      lib.nameValuePair library.name {
        inherit (library) collectionType;
        libraryOptions = getLibraryOptions {
          inherit (library) path kind typeOptions;
        };
      }
    ) model.libraries
    ++ map (
      library:
      lib.nameValuePair library.name {
        inherit (library) collectionType;
        libraryOptions =
          (getLibraryOptions {
            inherit (library) path kind typeOptions;
            root = "${config.host.jellyfin.media.mountPoint}/localized/ru";
          })
          // {
            PreferredMetadataLanguage = "ru";
            MetadataCountryCode = "RU";
            # Metadata belongs to this library; media and sidecars are hardlinked.
            MetadataSavers = [ ];
            SaveLocalMetadata = false;
            SaveSubtitlesWithMedia = false;
            SaveTrickplayWithMedia = false;
            EnableTrickplayImageExtraction = false;
            AutomaticallyAddToCollection = false;
            EnableEmbeddedEpisodeInfos = false;
          };
      }
    ) model.localizedLibraries
  );
}
