{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "audiobookshelf";
  containers.machine =
    { lib, utils, ... }:
    {
      services.audiobookshelf = {
        enable = true;
        port = 9292;
      };
      environment.systemPackages = [ pkgs.curl ];
      systemd.tmpfiles.rules = [ "d /srv/books 0755 audiobookshelf audiobookshelf -" ];
      systemd.services.audiobookshelf-reconcile =
        import ../../nixos/_mixins/audiobookshelf/reconcile-service.nix {
          inherit pkgs lib utils;
          port = 9292;
          apiTokenFile = "/run/api-token";
          oidc = {
            clientId = "books";
            issuerUrl = "https://identity.example.test";
            authorizationUrl = "https://identity.example.test/authorize";
            tokenUrl = "https://identity.example.test/token";
            userinfoUrl = "https://identity.example.test/userinfo";
            jwksUrl = "https://identity.example.test/jwks";
            secret.path = pkgs.writeText "oidc-secret" "test-secret";
          };
          settings = {
            backupSchedule = "15 4 * * *";
            scannerFindCovers = true;
          };
          libraries.books = {
            settings.hideSingleBookSeries = true;
            displayName = "Books";
            media.path = "/srv/books";
            media.contentType = "ebooks";
            icon = "database";
            provider = "google";
          };
        }
        // {
          wantedBy = [ ];
        };
    };
  testScript = builtins.readFile ./audiobookshelf/test.py;
}
