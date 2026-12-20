pkgs:
let
  common = pkgs.callPackage ./common { };
  trackerPrioritizer = pkgs.callPackage ./tracker-prioritizer {
    transmissionCommon = common;
  };
in
{
  inherit common;
  inherit (trackerPrioritizer) collector prioritizer;
  torrentCleaner = pkgs.callPackage ./torrent-cleaner {
    transmissionCommon = common;
  };
  torrentRepair = pkgs.callPackage ./torrent-repair {
    transmissionCommon = common;
  };
}
