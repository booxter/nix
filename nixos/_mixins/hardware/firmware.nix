{ config, lib, ... }:
{
  config = lib.mkIf (config.host.proxmox.guest == null) {
    hardware.enableRedistributableFirmware = true;

    services.fwupd.enable = true;
    # A Nordic 2.4 GHz USB receiver (VID:PID 1915:1025) can hang fwupd startup
    # via the nordic_hid plugin when it is plugged into a host.
    services.fwupd.daemonSettings.DisabledPlugins = [ "nordic_hid" ];

    # TODO: Fix this in nixpkgs and report the missing dependency to fwupd upstream.
    # fwupd 55359b8e2495 (2026-05-18) added PolicyKit checks to UpdateMetadata;
    # df1d936161fc (2026-05-22, PR #10367) made missing PolicyKit fail explicitly.
    # Both first shipped in 2.1.4-2 (2026-05-29), without a unit dependency.
    # On beast (2026-12-01, fwupd 2.1.10), activation stopped polkit at 05:19:32.
    # The refresh timer fired at 05:19:33, before polkit returned at 05:19:34,
    # and failed with "PolicyKit daemon is not available". The new system was
    # installed, but switch-to-configuration exited 4 and nixos-upgrade failed.
    systemd.services.fwupd-refresh = {
      requires = [ "polkit.service" ];
      after = [ "polkit.service" ];
    };
  };
}
