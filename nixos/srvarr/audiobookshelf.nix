{ config, lib, ... }:
let
  start = config.host.maintenance.schedules.audiobookshelf-backup.start;
  clock = map lib.toIntBase10 (lib.splitString ":" start);
in
{
  host.maintenance.jobs = {
    audiobookshelf-backup = {
      window = "audiobookshelf";
      durationMinutes = 30;
    };
    backup.after = [ "audiobookshelf-backup" ];
  };

  host.media.libraries = {
    books = {
      contentType = "ebooks";
      storage = {
        claim = "media";
        relativePath = "library/books";
      };
    };
    audiobooks = {
      contentType = "audiobooks";
      storage = {
        claim = "media";
        relativePath = "library/audiobooks";
      };
    };
  };

  host.audiobookshelf = {
    stateDir = "/data/.state/nixarr/audiobookshelf";
    publicHostName = "au.${config.host.network.publicDomain}";
    settings = {
      backupSchedule = "${toString (lib.last clock)} ${toString (builtins.head clock)} * * *";
      backupsToKeep = 2;
      maxBackupSize = 1;
    };
    libraries = {
      audiobooks = {
        displayName = "Audiobooks";
      };
      books = {
        displayName = "Books";
      };
    };
  };
}
