{
  config,
  extendModules,
  inputs,
  lib,
  pkgs,
  proxmoxTopology,
  ...
}:
let
  guest = config.host.proxmox.guest;
  bridgeName = "vmbr0";
  macAddress = config.host.network.macAddress;
in
{
  config = lib.mkMerge [
    (lib.mkIf (guest != null) (import ../disko/plain.nix { device = "/dev/sda"; }))
    (lib.mkIf (guest != null) {
      host.power.shutdown.leadSeconds.proxmox-guest = 150;

      host.autoUpgrade.claims.proxmox-guest.exclusions = [
        {
          hosts = proxmoxTopology.nodeNames;
        }
      ];

      virtualisation.proxmox = {
        inherit (guest) cores;
        name = config.networking.hostName;
        autoInstall = true;
        iso =
          lib.mkForce
            (pkgs.nixos (
              import ./installer.nix {
                inherit inputs pkgs;
                publicHostKey = config.host.ssh.publicHostKey;
                installedSystem = { inherit config extendModules; };
              }
            )).config.system.build.isoImage;
        memory = guest.memoryGiB * 1024;
        balloon = if guest.balloonGiB == null then null else guest.balloonGiB * 1024;
        cpu.cputype = "host";
        agent = {
          enabled = true;
          type = "virtio";
          freeze-fs-on-backup = true;
          fstrim_cloned_disks = true;
        };
        net = [
          (
            {
              model = "virtio";
              bridge = bridgeName;
            }
            // lib.optionalAttrs (macAddress != null) {
              macaddr = macAddress;
            }
          )
        ];
        scsi = [
          {
            file = "local:${toString guest.diskGiB}";
            discard = "on";
          }
        ];
        onboot = true;
      };

      boot.growPartition = true;
    })
  ];
}
