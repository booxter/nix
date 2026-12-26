{ inputs, pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "audiobookshelf";
  containers.machine =
    {
      config,
      lib,
      ...
    }:
    let
      cfg = config.host.audiobookshelf;
      credential = name: value: toString (pkgs.writeText name value);
      ebook = pkgs.runCommand "book.pdf" { nativeBuildInputs = [ pkgs.groff.perl ]; } ''
        echo 'Test cover' | ${pkgs.groff}/bin/groff -Tpdf > "$out"
      '';
    in
    {
      imports = [
        inputs.apinix.nixosModules.default
        ../../nixos/_mixins/audiobookshelf/options.nix
        ../../nixos/_mixins/audiobookshelf/backups.nix
        ../../nixos/_mixins/backups/client/options.nix
      ];
      host.audiobookshelf = {
        publicHostName = "books.example.test";
        stateDir = "/srv/audiobookshelf";
        libraries.books.displayName = "Books";
      };
      services.audiobookshelf = {
        enable = true;
        port = 9292;
        dataDir = cfg.stateDir;
        apinix =
          lib.recursiveUpdate
            (import ../../nixos/_mixins/audiobookshelf/apinix.nix {
              inherit lib;
              readers = [ "reader" ];
              libraries.books = cfg.libraries.books // {
                media.path = "/srv/books";
                media.contentType = "ebooks";
              };
              passwordFile = credential "bootstrap-password" "test-password";
              email = {
                user = credential "user" "books";
                pass = credential "pass" "smtp-test";
                fromAddress = credential "sender" "books@example.test";
                ereaderDevices = credential "devices.json" (
                  builtins.toJSON [
                    {
                      name = "Reader";
                      email = "reader@example.test";
                      availabilityOption = "specificUsers";
                      userNames = [
                        "reader"
                        "root"
                      ];
                    }
                  ]
                );
              };
              oidc = {
                clientId = "books";
                issuerUrl = "https://identity.example.test";
                authorizationUrl = "https://identity.example.test/authorize";
                tokenUrl = "https://identity.example.test/token";
                userinfoUrl = "https://identity.example.test/userinfo";
                jwksUrl = "https://identity.example.test/jwks";
                secret.path = credential "oidc-secret" "test-secret";
              };
            })
            {
              settings = {
                server = {
                  backupSchedule = "15 4 * * *";
                  scannerFindCovers = true;
                };
                email = {
                  host = "smtp.example.test";
                  port = 465;
                  secure = true;
                  rejectUnauthorized = true;
                };
              };
            };
      };
      environment.systemPackages = [
        pkgs.sqlite
        pkgs.curl
        pkgs.unzip
      ];
      systemd.tmpfiles.rules = [
        "d ${cfg.stateDir} 0700 audiobookshelf root -"
        "d /srv/books 0755 audiobookshelf audiobookshelf -"
        "C /srv/books/book.pdf 0644 audiobookshelf audiobookshelf - ${ebook}"
      ];
      systemd.services.audiobookshelf.serviceConfig = {
        StateDirectory = lib.mkForce null;
        WorkingDirectory = lib.mkForce cfg.stateDir;
      };
      systemd.services.apinix-audiobookshelf.wantedBy = lib.mkForce [ ];
    };
  testScript =
    { containers, ... }:
    ''
      BACKUP_PATHS = ${builtins.toJSON containers.machine.host.backups.sources.audiobookshelf.paths}
    ''
    + builtins.readFile ./audiobookshelf/test.py;
}
