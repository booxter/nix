{ lib, ... }:
let
  bothContentTypes = [
    "ebook"
    "audiobook"
  ];
  blockedSources = {
    audiobookbay = [ "audiobook" ];
    direct_download = [ "ebook" ];
    irc = bothContentTypes;
    jackett = bothContentTypes;
    libgen = [ "ebook" ];
    newznab = bothContentTypes;
    slskd = bothContentTypes;
    webshare = bothContentTypes;
  };
  prowlarrPriority = [
    {
      id = "prowlarr";
      enabled = true;
    }
  ];
in
{
  services.shelfmark.declarative.settings = {
    users = {
      REQUESTS_ENABLED = true;
      REQUEST_POLICY_DEFAULT_EBOOK = "download";
      REQUEST_POLICY_DEFAULT_AUDIOBOOK = "download";
      REQUESTS_ALLOW_BOOK_REQUEST_WITH_DOWNLOAD = true;
      REQUEST_POLICY_RULES = lib.concatLists (
        lib.mapAttrsToList (
          source: contentTypes:
          map (content_type: {
            inherit source content_type;
            mode = "blocked";
          }) contentTypes
        ) blockedSources
      );
    };
    hardcover_sync = {
      AUTO_DOWNLOAD_ENABLED = true;
      AUTO_DOWNLOAD_SOURCE_PRIORITY = prowlarrPriority;
      AUTO_DOWNLOAD_EBOOK_SOURCE_PRIORITY = prowlarrPriority;
      HARDCOVER_SYNC_INTERVAL = 15;
      HARDCOVER_SYNC_INTERVAL_UNIT = "minutes";
      # Users choose books in Shelfmark; do not import Hardcover reading shelves.
      HARDCOVER_SYNC_ENABLED = false;
    };

    # Source availability also applies to administrators and direct API calls.
    prowlarr_config.PROWLARR_ENABLED = true;
    download_sources.DIRECT_DOWNLOAD_ENABLED = false;
    audiobookbay_config.ABB_ENABLED = false;
    jackett_config.JACKETT_ENABLED = false;
    libgen_config.LIBGEN_SEARCH_ENABLED = false;
    newznab_config.NEWZNAB_ENABLED = false;
    slskd_config.SLSKD_ENABLED = false;
    webshare_config.WEBSHARE_ENABLED = false;
    irc.IRC_SERVER = "";
  };
}
