{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "audiobookshelf";
  containers.machine =
    {
      config,
      lib,
      utils,
      ...
    }:
    let
      cfg = config.host.audiobookshelf;
      ebook = pkgs.runCommand "book.pdf" { nativeBuildInputs = [ pkgs.groff.perl ]; } ''
        echo 'Test cover' | ${pkgs.groff}/bin/groff -Tpdf > "$out"
      '';
    in
    {
      imports = [
        ../../nixos/_mixins/audiobookshelf/options.nix
        ../../nixos/_mixins/audiobookshelf/backups.nix
        ../../nixos/_mixins/backups/client/options.nix
      ];
      host.audiobookshelf = {
        publicHostName = "books.example.test";
        settings = {
          backupSchedule = "15 4 * * *";
          scannerFindCovers = true;
        };
        libraries.books = {
          displayName = "Books";
          settings = {
            hideSingleBookSeries = true;
            markAsFinishedPercentComplete = 95;
          };
        };
      };
      services.audiobookshelf = {
        enable = true;
        port = 9292;
      };
      environment.systemPackages = [
        pkgs.curl
        pkgs.unzip
      ];
      systemd.tmpfiles.rules = [
        "d /srv/books 0755 audiobookshelf audiobookshelf -"
        "C /srv/books/book.pdf 0644 audiobookshelf audiobookshelf - ${ebook}"
      ];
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
            inherit (cfg) settings;
            libraries.books = cfg.libraries.books // {
              media.path = "/srv/books";
              media.contentType = "ebooks";
            };
          })
          {
            wantedBy = [ ];
            serviceConfig.RestartSec = "2s";
          };
    };
  testScript =
    { containers, ... }:
    ''
      BACKUP_PATHS = ${builtins.toJSON containers.machine.host.backups.sources.audiobookshelf.paths}
    ''
    + builtins.readFile ./audiobookshelf/test.py;
}
