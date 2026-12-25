{
  config,
  lib,
  ...
}:
{
  config = lib.mkIf (config.host.proxmox.node != null) {
    # Match individual VMs as they start or migrate, keeping the reserve and
    # pressure backoff per guest. Leave balloon targets and the THP policy alone.
    # Reclaim requests can release more memory than their requested size.
    host.memoryReclaim = {
      enable = lib.mkDefault true;
      cgroups = [ "qemu.slice/*.scope" ];
    };
  };
}
