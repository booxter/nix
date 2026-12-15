{ config, ... }:
{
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
      backupSchedule = "15 4 * * *";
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
