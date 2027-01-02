{ config, lib, ... }:
let
  GiB = 1024 * 1024 * 1024;
in
{
  config = lib.mkMerge [
    (lib.mkIf (config.host.nix.builder != null) {
      boot.kernel.sysctl."vm.swappiness" = lib.mkDefault 10;
      host.autoUpgrade.claims.builder = {
        switch.cadence = "weekly";
        reboot.cadence = "weekly";
      };
      host.autoUpgrade.availabilityGroups = [ "builders" ];
      nix.settings = import ./test-builds.nix;
      swapDevices = [
        {
          device = "/var/lib/swapfile";
          size = 16 * 1024;
        }
      ];
    })
    (lib.mkIf (config.host.nix.builder != null && config.host.proxmox.guest != null) {
      boot.kernel.sysctl."vm.swappiness" = 100;
      zramSwap = {
        enable = true;
        algorithm = "zstd";
        memoryMax = 16 * GiB;
        priority = 100;
      };
    })
  ];
}
