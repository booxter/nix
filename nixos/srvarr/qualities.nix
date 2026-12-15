let
  # Servarr orders qualities from least to most preferred. Group membership
  # comes from the application's quality profile schema.
  section =
    allowed:
    map (name: {
      inherit name allowed;
    });
  accept = section true;
  reject = section false;
in
{
  radarr =
    {
      any ? false,
      sd ? any,
      russian ? false,
    }:
    {
      cutoff = if any then "Bluray-480p" else "Remux-1080p";
      language =
        if any then
          "English"
        else if russian then
          "Russian"
        else
          "Original";
      items =
        section any [
          "Unknown"
          "WORKPRINT"
          "CAM"
          "TELESYNC"
          "TELECINE"
          "REGIONAL"
          "DVDSCR"
        ]
        ++ section sd [
          "SDTV"
          "DVD"
          "DVD-R"
          "WEB 480p"
          "Bluray-480p"
          "Bluray-576p"
        ]
        ++ accept [
          "HDTV-720p"
          "WEB 720p"
          "Bluray-720p"
          "HDTV-2160p"
        ]
        ++ accept (
          if any then
            [
              "Bluray-2160p"
              "WEB 2160p"
              "Remux-2160p"
            ]
          else if sd then
            [
              "WEB 2160p"
              "Remux-2160p"
              "Bluray-2160p"
            ]
          else
            [
              "WEB 2160p"
              "Bluray-2160p"
              "Remux-2160p"
            ]
        )
        ++ accept [
          "BR-DISK"
          "HDTV-1080p"
          "WEB 1080p"
          "Bluray-1080p"
          "Remux-1080p"
        ]
        ++ reject [ "Raw-HD" ];
    };

  sonarr =
    {
      any ? false,
      sd ? any,
    }:
    {
      cutoff = if any then "SDTV" else "Bluray-1080p Remux";
      items =
        section any [
          "Unknown"
          "SDTV"
        ]
        ++ section sd [
          "WEB 480p"
          "DVD"
          "Bluray-480p"
          "Bluray-576p"
        ]
        ++ accept [
          "HDTV-720p"
          "HDTV-1080p"
        ]
        ++ reject [ "Raw-HD" ]
        ++ accept [
          "WEB 720p"
          "Bluray-720p"
          "WEB 1080p"
          "Bluray-1080p"
          "Bluray-1080p Remux"
        ]
        ++ reject [
          "HDTV-2160p"
          "WEB 2160p"
          "Bluray-2160p"
          "Bluray-2160p Remux"
        ];
    };

  lidarr =
    {
      cutoff,
      any ? false,
      lossless ? false,
    }:
    {
      inherit cutoff;
      upgradeAllowed = any;
      minFormatScore = 0;
      cutoffFormatScore = 0;
      items =
        section any [
          "Unknown"
          "Trash Quality Lossy"
          "Poor Quality Lossy"
        ]
        ++ section (!lossless) [
          "Low Quality Lossy"
          "Mid Quality Lossy"
          "High Quality Lossy"
        ]
        ++ section (any || lossless) [ "Lossless" ]
        ++ reject [ "WAV" ];
    };
}
