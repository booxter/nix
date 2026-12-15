{ lib, library }:
lib.mapAttrs (_: list: {
  implementation = "RadarrListImport";
  enabled = true;
  enableAuto = true;
  monitor = "movieOnly";
  searchOnAdd = true;
  minimumAvailability = list.minimumAvailability or "announced";
  rootFolderPath = "${library}/${list.folder}";
  fields.url = "https://letterboxd-list-radarr.home.arpa${list.path}";
  inherit (list) qualityProfile tagNames;
}) (lib.importJSON ./radarr-lists.json)
