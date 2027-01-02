{ config, lib, ... }:
let
  enrolled = config.host.workstation.tunnelId != null;
in
{
  imports = [
    ../_mixins/workstation/identities.nix
    ../_mixins/workstation/builds.nix
    ../_mixins/workstation/workspace.nix
    ../_mixins/workstation/services.nix
    ../_mixins/workstation/tunnel.nix
    ../_mixins/workstation/metrics.nix
    ../_mixins/workstation/probe.nix
  ];

  system.stateVersion = "26.11";
  host.realm = "home";
  host.network.interfaces.ens18 = { };
  host.network.stableAddress.requiredBy = [ "workstation isolation" ];
  networking.enableIPv6 = false;
  services.avahi.enable = lib.mkForce false;

  systemd.services.workstation-mcp.wantedBy = lib.mkIf (!enrolled) (lib.mkForce [ ]);
  host.workstation.runtimeKeyFile = config.sops.secrets.workstation-tunnel.path;
  sops.secrets.workstation-tunnel = lib.mkIf enrolled {
    restartUnits = [ "workstation-tunnel.service" ];
  };

  host.proxmox.guest = {
    cores = 8;
    memoryGiB = 16;
    diskGiB = 150;
    vlan = config.host.site.networks.agents.vlan;
  };

  # A trusted operator transfers closures over inbound SSH.
  host.autoUpgrade.claims.workstation = {
    switch.cadence = "never";
    reboot.cadence = "never";
  };
}
