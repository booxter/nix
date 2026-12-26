{ config, lib, ... }:
let
  cfg = config.host.audiobookshelf;
in
{
  host.backups.sources.audiobookshelf = lib.mkIf (cfg != null) {
    title = "Audiobookshelf";
    paths = [
      "${cfg.stateDir}/metadata/backups"
      "/var/lib/apinix-audiobookshelf-setup"
    ];
  };
}
