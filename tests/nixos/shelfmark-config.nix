{ pkgs, ... }:
let
  apiKey = pkgs.writeText "shelfmark-test-api-key" "test-api-key";
in
pkgs.testers.runNixOSTest {
  name = "shelfmark-config";

  containers.machine = {
    imports = [
      ../../nixos/_mixins/shelfmark/declarative.nix
      ../../nixos/srvarr/shelfmark/policy.nix
    ];
    environment.systemPackages = [
      pkgs.curl
      pkgs.jq
    ];
    systemd.tmpfiles.rules = [ "f /run/prowlarr-api-key 0400 root root - test-prowlarr-key" ];
    services.shelfmark = {
      enable = true;
      environment = {
        AUTH_METHOD = "builtin";
        SHELFMARK_API_KEY = "test-api-key";
        INGEST_DIR = "/var/lib/shelfmark/books";
      };
      declarative = {
        enable = true;
        apiKeyFile = toString apiKey;
        interval = "3s";
        secretFiles.prowlarr_config.PROWLARR_API_KEY = "/run/prowlarr-api-key";
        settings = {
          prowlarr_config.PROWLARR_URL = "http://127.0.0.1:9";
          general.SEARCH_PAGE_TITLE = "Declarative library";
          downloads = {
            MAX_CONCURRENT_DOWNLOADS = 7;
            HARDLINK_TORRENTS = false;
          };
          search_mode.BOOK_LANGUAGE = [
            "en"
            "ru"
          ];
          advanced = {
            COVERS_CACHE_TTL = 0;
            MAIN_LOOP_SLEEP_TIME = 9;
            # This table has no environment-variable interface.
            PROWLARR_REMOTE_PATH_MAPPINGS = [
              {
                host = "transmission";
                remotePath = "/downloads";
                localPath = "/library";
              }
            ];
          };
        };
      };
    };
  };

  testScript = builtins.readFile ./shelfmark-config/test.py;
}
