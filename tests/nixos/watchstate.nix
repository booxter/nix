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
      inputs.apinix.nixosModules.default
      module
    ];
    options.host =
      lib.genAttrs [ "site" "sso" "jellyfin" "backups" ] (_: lib.mkOption { type = lib.types.attrs; })
      // {
        web.services = lib.mkOption { type = lib.types.attrsOf lib.types.attrs; };
      };

    config = {
      users.groups.restic-cloud = { };
      environment.systemPackages = [
        pkgs.redis
        pkgs.sqlite
        pkgs.jq
      ];
      services.jellyfin.enable = true;
      # Issue the test API key after completing Jellyfin's startup wizard.
      systemd.services.watchstate-config.wantedBy = lib.mkForce [ ];
      virtualisation = {
        memorySize = 4096;
        # Jellyfin requires at least 2 GiB free at startup.
        diskSize = 4096;
      };
      host = {
        site.timeZone = "Etc/UTC";
        sso = {
          applications.watchstate = {
            bootstrapOwner = "owner";
            roles.admin = "admins";
          };
          users.owner.groups = [ "admins" ];
        };
        jellyfin.media.mountPoint = "/media";
        web.services.jellyfin.upstream = "http://127.0.0.1:8096";
        watchstate = {
          backupStagingDirectory = "/backup";
          backendUrl = "http://127.0.0.1:8096";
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

  testScript =
    { nodes, ... }:
    let
      plugin =
        nodes.machine.services.jellyfin.apinix.resources.plugins."71552a5a5c5c4350a2aeebe451a30173";
    in
    builtins.readFile ./lib/jellyfin.py
    + ''
      with open("${plugin.configurationFile}") as settings:
          WEBHOOK = json.load(settings)["GenericOptions"][0]["WebhookUri"]
    ''
    + builtins.readFile ./watchstate.py;
}
