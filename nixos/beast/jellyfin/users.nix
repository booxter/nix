{ config, lib, ... }:
let
  model = import ./model.nix { inherit config lib; };
  passwordSecret = name: "jellyfin/users/${lib.toLower name}/password";
  familyLibraryPriority = [
    "Movies"
    "Family"
    "Attic"
    "Docu"
    "Anime"
  ];
  familyLibraryOrder =
    familyLibraryPriority
    ++ lib.sort builtins.lessThan (
      lib.subtractLists familyLibraryPriority (map (library: library.name) model.libraries)
    );
  definitions = [
    {
      name = "Ihar";
      isFamily = true;
      isAdmin = true;
      isAdult = true;
      allowWrite = true;
    }
    {
      name = "jellyfin";
      isFamily = true;
      isAdmin = false;
      isAdult = false;
    }
    {
      name = "Kasia";
      isFamily = true;
      isAdult = true;
      allowWrite = true;
    }
    {
      name = "Vatslau";
      isFamily = true;
      audioLanguagePreference = "eng";
      isKid = true;
    }
    {
      name = "Guest";
      isFamily = true;
      isAdmin = false;
      isAdult = false;
      allowWrite = false;
    }
    {
      name = "DZ";
      isAdmin = false;
      isKid = false;
      isAdult = false;
      isGuest = true;
    }
    {
      name = "ZD";
      isAdmin = false;
      isKid = false;
      isAdult = true;
      isGuest = true;
    }
    {
      name = "ZS";
      isAdmin = false;
      isKid = false;
      isAdult = false;
      isGuest = true;
      extraLibraries = [ "Attic" ];
    }
    {
      name = "Olga";
      isAdmin = false;
      isKid = false;
      isAdult = false;
      isGuest = true;
    }
    {
      name = "Alex";
      localized = true;
      isGuest = true;
      extraLibraries = [ "Attic" ];
      excludedLibraries = [
        "Anime"
        "Stand-up"
      ];
      orderedLibraries = [
        "Movies"
        "Attic"
        "Family"
        "Docu"
        "Music"
        "Shows"
      ];
      audioLanguagePreference = "rus";
      subtitleLanguagePreference = "rus";
      subtitleMode = "Smart";
      allowedTags = [
        "language_Russian"
        "non_media"
      ];
    }
  ];
  getUser =
    {
      name,
      isAdmin ? false,
      allowWrite ? false,
      isKid ? false,
      isAdult ? false,
      isGuest ? false,
      isFamily ? false,
      localized ? false,
      extraLibraries ? [ ],
      excludedLibraries ? [ ],
      # Family preferences are independent of library access and write permissions.
      orderedLibraries ? if isFamily then familyLibraryOrder else null,
      audioLanguagePreference ? if isFamily then "OriginalLanguage" else null,
      subtitleLanguagePreference ? "eng",
      subtitleMode ? if isFamily then "Always" else null,
      allowedTags ? null,
    }:
    let
      libraryName = name: if localized then model.localizedNames.${name} or name else name;
      # Libraries without a localized mirror, such as Music, stay shared.
      enabledLibraries = map libraryName (
        lib.subtractLists excludedLibraries (
          [ "Family" ]
          ++ lib.optionals (!isKid) [
            "Movies"
            "Shows"
            "Anime"
            "Docu"
            "Stand-up"
            "Music"
          ]
          ++ lib.optionals isAdult [
            "Attic"
            "Fruit"
            "Fruitsies"
          ]
          ++ extraLibraries
        )
      );
    in
    lib.nameValuePair name {
      passwordFile = config.sops.secrets.${passwordSecret name}.path;
      policy = lib.filterAttrs (_: value: value != null) {
        enabledFolderNames = enabledLibraries;
        IsAdministrator = isAdmin;
        EnableAllFolders = false;
        EnableCollectionManagement = allowWrite || isAdmin;
        EnableContentDownloading = true;
        LoginAttemptsBeforeLockout = 3;
        # 10 Mbps per stream leaves room on the 35 Mbps uplink for backups.
        RemoteClientBitrateLimit = 10 * 1000 * 1000;
        AllowedTags = allowedTags;
        MaxActiveSessions = if isGuest then 4 else null;
      };
      configuration = lib.filterAttrs (_: value: value != null) {
        DisplayMissingEpisodes = true;
        SubtitleLanguagePreference = subtitleLanguagePreference;
        SubtitleMode = subtitleMode;
        AudioLanguagePreference = audioLanguagePreference;
        PlayDefaultAudioTrack = if audioLanguagePreference != null then false else null;
        orderedViewNames =
          if orderedLibraries == null then
            null
          else
            lib.intersectLists enabledLibraries (map libraryName orderedLibraries);
      };
    };
in
{
  sops.secrets = lib.genAttrs (map (user: passwordSecret user.name) definitions) (_: { });
  services.jellyfin.apinix.resources.users = builtins.listToAttrs (map getUser definitions);
}
