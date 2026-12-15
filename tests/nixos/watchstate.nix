{ inputs, pkgs, ... }:
let
  module = ../../nixos/_mixins/watchstate;
in
pkgs.testers.runNixOSTest {
  name = "watchstate";
  nodes.machine = { lib, ... }: {
    imports = [
      inputs.sops-nix.nixosModules.sops
      ./lib/sops.nix
      module
    ];
    disabledModules = map (file: module + "/${file}.nix") [
      "assertions"
      "webhook"
      "backups"
      "web"
    ];
    options.host = lib.genAttrs [ "site" "sso" "jellyfin" "web" ] (
      _: lib.mkOption { type = lib.types.attrs; }
    );

    config = {
      services.jellyfin.enable = true;
      networking.firewall.allowedTCPPorts = [ 8096 ];
      # Issue the test API key after completing Jellyfin's startup wizard.
      systemd.services.watchstate-config.wantedBy = lib.mkForce [ ];
      virtualisation = {
        memorySize = 4096;
        diskSize = 8192;
      };
      host = {
        site.timeZone = "Etc/UTC";
        sso.applications.watchstate.bootstrapOwner = "owner";
        jellyfin.media.mountPoint = "/media";
        web.services.jellyfin.upstream = "http://127.0.0.1:8096";
        watchstate = {
          backupStagingDirectory = "/backup";
          backendUrl = "http://host.containers.internal:8096";
          settings = {
            import.enabled = true;
            export.enabled = true;
            options.DISABLE_MARK_UNPLAYED = true;
            options.client.http_version = 1.1;
          };
        };
      };
      systemd.tmpfiles.rules = [ "d /media/library 0755 root root - -" ];
      testSupport.sops.values = {
        "watchstate/backends" = builtins.toJSON { source = "viewer"; };
        "watchstate/system/password" = "original-password";
        "watchstate/apiKey" = "0123456789abcdef0123456789abcdef";
        "watchstate/systemSecret" = "abcdef0123456789abcdef0123456789";
      };
    };
  };

  testScript = builtins.readFile ./lib/jellyfin.py + builtins.readFile ./watchstate.py;
}
