{ inputs, pkgs }:
let
  inherit (pkgs) lib;
  plugins = builtins.attrValues (import ../../nixos/beast/pkgs/jellyfin-plugins { inherit pkgs; });
in
pkgs.testers.runNixOSTest {
  name = "jellyfin-plugin-set";
  node.specialArgs = { inherit inputs; };
  containers.machine = {
    services.jellyfin = {
      enable = true;
      package = pkgs.jellyfin;
    };

    services.meilisearch = {
      enable = true;
      listenAddress = "127.0.0.1";
      masterKeyFile = pkgs.writeText "meilisearch-test-key" "catalogue-test-key";
      settings.env = "development";
    };
    systemd.services.jellyfin.environment = {
      MEILI_URL = "http://127.0.0.1:7700";
      MEILI_MASTER_KEY = "catalogue-test-key";
    };
    imports = [
      ./lib/jellyfin-config.nix
      ../../nixos/_mixins/maintenance
      ../../common/_mixins/observability/textfiles.nix
      { options.host.observability.enable = lib.mkEnableOption "observability"; }
      ../../nixos/beast/jellyfin/scheduled-tasks.nix
    ];
    _module.args.fleetInventory.maintenanceSchedules.machine.jellyfin-language-tags-incremental = {
      start = {
        hour = 3;
        minute = 7;
      };
      every.days = 1;
      durationMinutes = 60;
      recoveryMinutes = 0;
      actions = [ "jellyfin-language-tags-incremental" ];
    };
    systemd.services.apinix-jellyfin.wantedBy = lib.mkForce [ ];
    systemd.timers.apinix-jellyfin.wantedBy = lib.mkForce [ ];
    services.jellyfin.declarative.plugins = map (plugin: {
      name = plugin.pluginName;
      id = plugin.pluginId;
    }) plugins;
    environment.systemPackages = [ pkgs.curl ];
  };
  testScript = ''
    EXPECTED = ${
      builtins.toJSON (
        builtins.listToAttrs (
          map (plugin: {
            name = lib.replaceStrings [ "-" ] [ "" ] plugin.pluginId;
            value = plugin.version;
          }) plugins
        )
      )
    }
  ''
  + builtins.readFile ./lib/jellyfin.py
  + builtins.readFile ./jellyfin-plugin-set/test.py;
}
