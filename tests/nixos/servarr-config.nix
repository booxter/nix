{ pkgs, ... }:
let
  inherit (pkgs) lib;
  apps = [
    "radarr"
    "sonarr"
    "lidarr"
    "prowlarr"
  ];
  key = "servarr-config-test-key";
in
pkgs.testers.runNixOSTest {
  name = "servarr-config";
  containers.machine = {
    imports = [
      ../../nixos/srvarr/servarr-profiles.nix
    ]
    ++ map (name: import ../../nixos/_mixins/servarr/declarative.nix { inherit name; }) apps;
    services = lib.genAttrs apps (name: {
      enable = true;
      package = pkgs.${name};
      settings.auth.apiKey = key;
      declarative = {
        enable = true;
        apiKeyFile = toString (pkgs.writeText "test-key" key);
        resourceFiles = lib.optionalAttrs (name == "prowlarr") {
          indexer = "/run/private-indexers";
        };
        resources = {
          tag.managed = { };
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
                fields.port = 9092;
              };
            }
        );
        settings =
          lib.optionalAttrs (name != "prowlarr") {
            mediamanagement.copyUsingHardlinks = name != "lidarr";
            naming.replaceIllegalCharacters = true;
          }
          // lib.optionalAttrs (name == "lidarr") {
            metadataprovider.writeAudioTags = "sync";
          };
      };
    });
    environment.systemPackages = [ pkgs.curl ];
    systemd.services = lib.genAttrs (map (name: "${name}-config") apps) (_: {
      wantedBy = lib.mkForce [ ];
    });
  };
  testScript = builtins.readFile ./servarr-config/test.py;
}
