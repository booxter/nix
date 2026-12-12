{ lib, ... }:
let
  markers = "Original English with voice-over markers";
  language = value: {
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
        "${preference} English".English = 1;
        "${preference} Russian".Russian = 11;
        "Prefer Polish".Polish = 12;
        "Prefer Czech".Czech = 25;
        "Prefer Ukrainian".Ukrainian = if movies then 32 else 30;
      };
      hd = {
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
    in
    {
      customformat = lib.mapAttrs (_: specs: {
        includeCustomFormatWhenRenaming = false;
        specifications = lib.mapAttrs (_: language) specs;
      }) languages;
      qualityprofile = {
        Any.upgradeAllowed = false;
        "Default HD" = hd;
        "Default HD or Worse" = hd;
      }
      // (
        if movies then
          {
            "Default HD - Russian Audio" = hd // {
              cutoffFormatScore = 0;
              scores = hd.scores // {
                ${markers} = 0;
              };
            };
          }
        else
          {
            "Default HD or Worse - Russian Audio" = hd // {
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
    customformat.${markers}.specifications = {
      "Original English and MVO, DVO, or AVO" = {
        required = true;
        negate = false;
        fields.value = ''(?i)(?=.*\b(?:MVO|DVO|AVO)\b)(?=.*\bOriginal\s*\(?Eng\b)'';
      };
      "Russian not already scored" = language 11 // {
        required = true;
        negate = true;
      };
    };
  };

  services.sonarr.declarative.resources = profiles "sonarr";

  services.lidarr.declarative.resources.qualityprofile = {
    Any.upgradeAllowed = true;
    Standard.upgradeAllowed = false;
    Lossless.upgradeAllowed = false;
  };
}
