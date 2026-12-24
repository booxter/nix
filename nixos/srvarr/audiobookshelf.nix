{ config, ... }:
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
      backupSchedule = config.host.maintenance.schedules.audiobookshelf-backup.start.dailyCron;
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
