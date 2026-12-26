{ inputs, pkgs, ... }:
let
  inherit (pkgs) lib;
  apps = [
    "radarr"
    "sonarr"
    "lidarr"
    "prowlarr"
  ];
  key = "servarr-config-test-key";
  lists = import ../../nixos/srvarr/radarr-lists.nix {
    inherit lib;
    library = "/srv";
  };
  serverName = "api.radarr.video";
  pki = import ./lib/tls-pki.nix { inherit pkgs serverName; };
in
pkgs.testers.runNixOSTest {
  name = "servarr-config";
  containers.machine = {
    networking.hosts."127.0.0.1" = [ serverName ];
    security.pki.certificateFiles = [ "${pki}/ca.crt" ];
    imports = [
      {
        services.nginx = {
          enable = true;
          virtualHosts.${serverName} = {
            onlySSL = true;
            sslCertificate = "${pki}/server.crt";
            sslCertificateKey = "${pki}/server.key";
            locations."= /v1/movie/1".alias = ./nfs-btrfs-reflink/radarr-metadata.json;
          };
        };
      }
      inputs.apinix.nixosModules.default
      ../../nixos/srvarr/servarr-profiles.nix
      (import ../../nixos/srvarr/radarr-movie-profiles.nix { root = "/srv/family"; })
    ];
    systemd.tmpfiles.rules = [
      "d /srv/family 0755 radarr radarr -"
      "d /srv/movies 0755 radarr radarr -"
    ];
    services = lib.genAttrs apps (name: {
      enable = true;
      package = pkgs.${name};
      settings.auth.apiKey = key;
      apinix = {
        apiVersion =
          if
            builtins.elem name [
              "radarr"
              "sonarr"
            ]
          then
            3
          else
            1;
        enable = true;
        apiKeyFile = toString (pkgs.writeText "test-key" key);
        resourceFiles = lib.optionalAttrs (name == "prowlarr") {
          indexer = {
            path = "/run/private-indexers";
            format = "json";
          };
        };
        resources = {
          tag = lib.genAttrs ([ "managed" ] ++ lib.optional (name == "radarr") "shorts") (_: { });
        }
        // lib.optionalAttrs (name == "radarr") {
          importlist.Shorts = lists."alegna94/pixar-shorts" // {
            enabled = false;
            enableAuto = false;
            tagNames = [ "shorts" ];
            fields.url = "https://example.test/shorts";
          };
          rootfolder = {
            "/srv/family" = { };
            "/srv/movies" = { };
          };
        }
        // (
          if name == "prowlarr" then
            {
              appprofile.Standard.enableRss = false;
            }
          else
            {
              downloadclient.Local = {
                implementation = "Transmission";
                enable = false;
                priority = 2;
                fields.port = 9092;
              };
            }
        );
        settings =
          lib.optionalAttrs (name != "prowlarr") {
            mediamanagement.copyUsingHardlinks = name != "lidarr";
            naming = {
              replaceIllegalCharacters = true;
            }
            // lib.optionalAttrs (name == "sonarr") {
              colonReplacementFormat = "Smart";
              multiEpisodeStyle = "PrefixedRange";
            };
          }
          // lib.optionalAttrs (name == "lidarr") {
            metadataprovider.writeAudioTags = "sync";
          };
      };
    });
    environment.systemPackages = [ pkgs.curl ];
    systemd.services = lib.genAttrs (map (name: "apinix-${name}") apps) (_: {
      wantedBy = lib.mkForce [ ];
    });
  };
  testScript = builtins.readFile ./servarr-config/test.py;
}
