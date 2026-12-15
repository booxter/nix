{ lib, ... }:
let
  qualities = import ./qualities.nix;
  markers = "Original English with voice-over markers";
  language = value: {
    implementation = "LanguageSpecification";
    required = false;
    negate = false;
    fields = {
      inherit value;
      exceptLanguage = false;
    };
  };

  profiles =
    app:
    let
      movies = app == "radarr";
      preference = if movies then "Prefer with" else "Prefer";
      languages = {
        "${preference} English" = "English";
        "${preference} Russian" = "Russian";
        "Prefer Polish" = "Polish";
        "Prefer Czech" = "Czech";
        "Prefer Ukrainian" = "Ukrainian";
      };
      hd = qualities.${app} { } // {
        minUpgradeFormatScore = 1;
        upgradeAllowed = true;
        minFormatScore = 0;
        cutoffFormatScore = if movies then 67 else 0;
        scores = {
          "${preference} English" = 50;
          "${preference} Russian" = 17;
          "Prefer Polish" = 5;
          "Prefer Czech" = 3;
          "Prefer Ukrainian" = 7;
        }
        // lib.optionalAttrs movies { ${markers} = 16; };
      };
      family = hd // {
        cutoffFormatScore = 50;
        scores = hd.scores // {
          "Prefer with Russian" = 0;
          ${markers} = 0;
        };
      };
    in
    {
      customformat = lib.mapAttrs (_: label: {
        includeCustomFormatWhenRenaming = false;
        specifications.${label} = language label;
      }) languages;
      qualityprofile = {
        Any = qualities.${app} { any = true; } // {
          upgradeAllowed = false;
          minFormatScore = 0;
          cutoffFormatScore = 0;
          minUpgradeFormatScore = 1;
          scores = lib.mapAttrs (_: _: 0) hd.scores;
        };
        "Default HD" = hd;
        "Default HD or Worse" = hd // qualities.${app} { sd = true; };
      }
      // (
        if movies then
          {
            "Family HD" = family;
            "Family HD or Worse" = family // qualities.radarr { sd = true; };
            "Default HD - Russian Audio" =
              hd
              // qualities.radarr { russian = true; }
              // {
                cutoffFormatScore = 0;
                scores = hd.scores // {
                  ${markers} = 0;
                };
              };
          }
        else
          {
            "Default HD or Worse - Russian Audio" =
              hd
              // qualities.sonarr { sd = true; }
              // {
                minFormatScore = 100;
                cutoffFormatScore = 100;
                scores = hd.scores // {
                  "Prefer Russian" = 100;
                };
              };
          }
      );
    };
in
{
  services.radarr.declarative.resources = lib.recursiveUpdate (profiles "radarr") {
    customformat.${markers} = {
      includeCustomFormatWhenRenaming = false;
      specifications = {
        "Original English and MVO, DVO, or AVO" = {
          implementation = "ReleaseTitleSpecification";
          required = true;
          negate = false;
          fields.value = ''(?i)(?=.*\b(?:MVO|DVO|AVO)\b)(?=.*\bOriginal\s*\(?Eng\b)'';
        };
        "Russian not already scored" = language "Russian" // {
          required = true;
          negate = true;
        };
      };
    };
  };

  services.sonarr.declarative.resources = profiles "sonarr";

  services.lidarr.declarative.resources.qualityprofile = {
    Any = qualities.lidarr {
      any = true;
      cutoff = "High Quality Lossy";
    };
    Standard = qualities.lidarr { cutoff = "Low Quality Lossy"; };
    Lossless = qualities.lidarr {
      lossless = true;
      cutoff = "Lossless";
    };
  };
}
