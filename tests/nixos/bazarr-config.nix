{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "bazarr-config";
  containers.machine = {
    imports = [ ../../nixos/_mixins/bazarr/declarative.nix ];
    services.bazarr = {
      enable = true;
      declarative = {
        enable = true;
        settings.general = {
          minimum_score = 83;
          path_mappings = [
            [
              "/source"
              "/target"
            ]
          ];
          movie_default_enabled = true;
        };
        secretFiles = {
          sonarr.apikey = toString (pkgs.writeText "test-api-key" "bazarr-test-key");
          opensubtitlescom.username = toString (pkgs.writeText "username" "fixture-user");
          opensubtitlescom.password = "/run/subtitle-password";
        };
        languages = [
          "en"
          "cs"
        ];
        profiles.Managed.items = [
          {
            id = 1;
            language = "en";
          }
          {
            id = 4;
            language = "cs";
            audio_exclude = "True";
          }
        ];
        defaults.movie = "Managed";
      };
    };
    systemd.services.bazarr-config.wantedBy = pkgs.lib.mkForce [ ];
  };
  testScript = builtins.readFile ./bazarr-config/test.py;
}
