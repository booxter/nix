{ config, ... }:
{
  host.downloads.routes = {
    shelfmark-torrent = {
      client = "transmission";
      label = "shelfmark";
      storage = {
        claim = "media";
        relativePath = "torrents/shelfmark";
      };
    };
    shelfmark-usenet = {
      client = "sabnzbd";
      category = "shelfmark";
      storage = {
        claim = "media";
        relativePath = "usenet/shelfmark";
      };
    };
  };

  host.shelfmark = {
    stateDir = "/data/.state/nixarr/shelfmark";
    publicHostName = "shelf.${config.host.network.publicDomain}";
    libraries = {
      ebooks = "books";
      audiobooks = "audiobooks";
    };
    downloads = {
      torrent = "shelfmark-torrent";
      usenet = "shelfmark-usenet";
    };
  };

  # Shelfmark's UI caps this at 10. Torrent monitoring holds worker slots while
  # waiting for peers, so retain the larger environment override.
  services.shelfmark.environment.MAX_CONCURRENT_DOWNLOADS = "100";

  services.shelfmark.declarative.settings = {
    downloads = {
      # Keep multi-file ebook releases as separate Audiobookshelf items.
      FILE_ORGANIZATION = "rename";
      FILE_ORGANIZATION_AUDIOBOOK = "organize";
      # The torrent and library directories are separate sandbox mounts.
      HARDLINK_TORRENTS = false;
      HARDLINK_TORRENTS_AUDIOBOOK = false;
      TEMPLATE_RENAME = "{Author} - {Title} ({Year})";
      TEMPLATE_ORGANIZE = "{Author}/{Title} ({Year})/{Title} ({Year})";
      TEMPLATE_AUDIOBOOK_ORGANIZE = "{Author}/{Title} ({Year})/{Title} ({Year})";
    };
    general = {
      SEARCH_PAGE_TITLE = "Book Search & Download";
      SUPPORTED_FORMATS = [
        "epub"
        "mobi"
        "azw3"
        "fb2"
        "djvu"
        "cbz"
        "cbr"
        "pdf"
      ];
      SUPPORTED_AUDIOBOOK_FORMATS = [
        "m4b"
        "mp3"
        "m4a"
      ];
    };
    search_mode = {
      SEARCH_MODE = "universal";
      BOOK_LANGUAGE = [ "en" ];
      METADATA_PROVIDER = "hardcover";
      DEFAULT_RELEASE_SOURCE = "prowlarr";
    };
    hardcover = {
      HARDCOVER_ENABLED = true;
      HARDCOVER_AUTO_REMOVE_ON_DOWNLOAD = true;
    };
    openlibrary.OPENLIBRARY_ENABLED = false;
    download_sources = {
      DIRECT_DOWNLOAD_ENABLED = false;
      SOURCE_PRIORITY =
        map
          (id: {
            inherit id;
            enabled = true;
          })
          [
            "aa-slow-nowait"
            "aa-slow-wait"
            "welib"
            "zlib"
          ];
    };
    mirrors = {
      AA_MIRROR_URLS = [
        "https://annas-archive.gl"
        "https://annas-archive.pk"
        "https://annas-archive.vg"
        "https://annas-archive.gd"
      ];
      ZLIB_MIRROR_URLS = [ "https://z-lib.fm" ];
      WELIB_MIRROR_URLS = [ "https://welib.org" ];
    };
    prowlarr_config = {
      PROWLARR_ENABLED = true;
      PROWLARR_URL = "http://localhost:9696/";
      PROWLARR_INDEXERS = [
        "12"
        "3"
        "7"
        "16"
        "5"
        "8"
        "10"
      ];
    };
    prowlarr_clients = {
      TRANSMISSION_CATEGORY_AUDIOBOOK = "shelfmark";
      TRANSMISSION_USERNAME = "root";
      SABNZBD_CATEGORY_AUDIOBOOK = "audiobooks";
      PROWLARR_TORRENT_ACTION = "keep";
      PROWLARR_USENET_ACTION = "move";
    };
    users = {
      REQUESTS_ENABLED = false;
      REQUEST_POLICY_DEFAULT_AUDIOBOOK = "request_release";
      REQUEST_POLICY_DEFAULT_EBOOK = "blocked";
      REQUEST_POLICY_RULES = [
        {
          source = "audiobookbay";
          content_type = "audiobook";
          mode = "blocked";
        }
        {
          source = "irc";
          content_type = "audiobook";
          mode = "blocked";
        }
      ];
    };
  };
}
