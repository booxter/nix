_final: prev:
let
  withPatch =
    package: patch:
    package.overrideAttrs (old: {
      patches = (old.patches or [ ]) ++ [ patch ];
    });
  pve-qemu-server = withPatch prev.pve-qemu-server ../../../patches/qm-migrate-conntrack-default.patch;
  # The qm executable in proxmox-ve comes from the HA manager's wrapper.
  pve-ha-manager = prev.pve-ha-manager.override { inherit pve-qemu-server; };
  pve-manager = withPatch (prev.pve-manager.override {
    inherit pve-ha-manager;
  }) ../../../patches/pve-manager-disable-subscription-popup.patch;
in
{
  inherit pve-ha-manager pve-manager pve-qemu-server;
  proxmox-ve = prev.proxmox-ve.override { inherit pve-ha-manager pve-manager pve-qemu-server; };
}
