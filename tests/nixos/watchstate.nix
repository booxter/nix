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
    options.host = lib.genAttrs [ "site" "sso" "jellyfin" ] (
      _: lib.mkOption { type = lib.types.attrs; }
    );

    config = {
      virtualisation = {
        memorySize = 4096;
        diskSize = 8192;
      };
      host = {
        site.timeZone = "Etc/UTC";
        sso.applications.watchstate.bootstrapOwner = "owner";
        jellyfin.media.mountPoint = "/media";
        watchstate.backupStagingDirectory = "/backup";
      };
      systemd.tmpfiles.rules = [ "d /media/library 0755 root root - -" ];
      testSupport.sops.values = {
        "watchstate/system/password" = "original-password";
        "watchstate/apiKey" = "0123456789abcdef0123456789abcdef";
        "watchstate/systemSecret" = "abcdef0123456789abcdef0123456789";
      };
    };
  };

  testScript = builtins.readFile ./watchstate.py;
}
