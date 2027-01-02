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

  # Keep queue receipts on the root filesystem even if a job fills its log volume.
  disko.devices.disk.main.content.partitions.joblogs = {
    priority = 10;
    size = "2G";
    content = {
      type = "filesystem";
      format = "ext4";
      mountpoint = "/var/lib/workstation-jobs/task_logs";
      mountOptions = [
        "nodev"
        "nosuid"
        "noexec"
      ];
    };
  };
  systemd.tmpfiles.rules = [ "d /var/lib/workstation-jobs/task_logs 0700 zoltar zoltar -" ];
  systemd.services.workstation-jobs.unitConfig.RequiresMountsFor =
    "/var/lib/workstation-jobs/task_logs";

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
