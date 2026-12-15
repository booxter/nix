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
        lib.recursiveUpdate
          (import ../../nixos/_mixins/audiobookshelf/reconcile-service.nix {
            inherit pkgs lib utils;
            port = 9292;
            mailFile = pkgs.writeText "mail.json" (
              builtins.toJSON {
                host = "smtp.example.test";
                port = 465;
                secure = true;
                rejectUnauthorized = true;
                user = "books";
                pass = "smtp-test";
                fromAddress = "books@example.test";
                ereaderDevices = [
                  {
                    name = "Reader";
                    email = "reader@example.test";
                    users = [ "reader" ];
                  }
                ];
              }
            );
            passwordFile = pkgs.writeText "bootstrap-password" "test-password";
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
          })
          {
            wantedBy = [ ];
            serviceConfig.RestartSec = "2s";
          };
    };
  testScript = builtins.readFile ./audiobookshelf/test.py;
}
