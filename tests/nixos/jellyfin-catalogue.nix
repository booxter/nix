{ inputs, pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "jellyfin-catalogue";
  node.specialArgs = { inherit inputs; };
  containers.machine = {
    imports = [ ./lib/jellyfin-config.nix ];
    services.jellyfin = {
      enable = true;
      package = pkgs.jellyfin;
      apinix.resources.users.viewer = {
        passwordFile = "/run/viewer-password";
        policy = {
          EnableAllFolders = false;
          enabledFolderNames = [ "Фильмы" ];
        };
        configuration = {
          SubtitleMode = "Smart";
          orderedViewNames = [ "Фильмы" ];
        };
      };
      apinix.resources.libraries."Фильмы" = {
        collectionType = "movies";
        libraryOptions = {
          PathInfos = [ { Path = "/srv/movies"; } ];
          TypeOptions = [
            {
              Type = "Movie";
              MetadataFetchers = [ ];
            }
          ];
          EnableRealtimeMonitor = false;
        };
      };
      apinix.settings = {
        system = {
          ServerName = "catalogue-test";
          PluginRepositories = [
            {
              Name = "Existing repository";
              Url = "http://127.0.0.1:8181/existing.json";
              Enabled = true;
            }
          ];
        };
        encoding.EncodingThreadCount = 3;
        network.KnownProxies = [ "127.0.0.1" ];
        metadata.UseFileCreationTimeForDateAdded = false;
      };
    };
    services.nginx.virtualHosts.jellyfin-plugins = {
      root = pkgs.lib.mkForce (pkgs.writeTextDir "manifest.json" (builtins.toJSON [ ]));
      locations."= /existing.json".alias = pkgs.writeText "existing.json" (builtins.toJSON [ ]);
    };
    systemd.tmpfiles.rules = [ "d /srv/movies 0755 root root -" ];
    environment.systemPackages = [ pkgs.curl ];
  };
  testScript = builtins.readFile ./lib/jellyfin.py + builtins.readFile ./jellyfin-catalogue/test.py;
}
