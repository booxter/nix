_final: prev:
let
  withPatches =
    package: patches:
    package.overrideAttrs (old: {
      patches = (old.patches or [ ]) ++ patches;
    });
  pve-qemu-server = withPatches prev.pve-qemu-server [
    ../../../patches/qm-migrate-conntrack-default.patch
    ../../../patches/qemu-server-migration-ssh-agent.patch
  ];
  # The qm executable in proxmox-ve comes from the HA manager's wrapper.
  pve-ha-manager = prev.pve-ha-manager.override { inherit pve-qemu-server; };
  pve-manager = withPatches (prev.pve-manager.override {
    inherit pve-ha-manager;
  }) [ ../../../patches/pve-manager-disable-subscription-popup.patch ];
in
{
  inherit pve-ha-manager pve-manager pve-qemu-server;
  proxmox-ve = prev.proxmox-ve.override { inherit pve-ha-manager pve-manager pve-qemu-server; };
}
