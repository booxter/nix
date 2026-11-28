{ pkgs, ... }:
let
  inherit (pkgs) lib;
in
pkgs.testers.runNixOSTest {
  name = "beast-storage-boot";

  nodes.machine =
    { config, ... }:
    {
      imports = [ ../../nixos/_mixins/storage/volumes ];

      options.host.storage.btrfs.snapshots = lib.mkOption {
        type = lib.types.attrsOf lib.types.anything;
        default = { };
      };

      config = {
        host.storage.volumes =
          (import ../../nixos/beast/storage.nix { inherit config; }).host.storage.volumes;
        virtualisation.fileSystems =
          (import ../../nixos/_mixins/storage/volumes/config.nix { inherit config lib; }).fileSystems;
        services.openssh.enable = true;
      };
    };

  testScript = ''
    machine.start()
    machine.wait_for_open_port(22)
    machine.succeed("systemctl is-active sshd.service")
    machine.fail("findmnt /volume2")
    machine.fail("findmnt /volume2/Media/torrents")
    machine.fail("systemctl is-active emergency.target")
  '';
}
