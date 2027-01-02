{ config, lib, ... }:
let
  enrolled = config.host.zoltar.tunnelId != null;
in
{
  imports = [
    ./identities.nix
    ./builds.nix
    ./workspace.nix
    ./services.nix
    ./tunnel.nix
    ./metrics.nix
    ./probe.nix
  ];

  system.stateVersion = "26.11";
  host.realm = "home";
  host.trusted = false;
  host.network.interfaces.ens18 = { };
  host.network.stableAddress.requiredBy = [ "Zoltar isolation" ];
  networking.enableIPv6 = false;
  services.avahi.enable = lib.mkForce false;

  # Keep queue receipts on the root filesystem even if a job fills its log volume.
  disko.devices.disk.main.content.partitions.joblogs = {
    priority = 10;
    size = "2G";
    content = {
      type = "filesystem";
      format = "ext4";
      mountpoint = "/var/lib/zoltar-jobs/task_logs";
      mountOptions = [
        "nodev"
        "nosuid"
        "noexec"
      ];
    };
  };

  systemd.services.zoltar-mcp.wantedBy = lib.mkIf (!enrolled) (lib.mkForce [ ]);
  host.zoltar.runtimeKeyFile = config.sops.secrets.zoltar-tunnel.path;
  sops.secrets.zoltar-tunnel = lib.mkIf enrolled {
    restartUnits = [ "zoltar-tunnel.service" ];
  };

  host.proxmox.guest = {
    cores = 8;
    memoryGiB = 16;
    diskGiB = 150;
    vlan = config.host.site.networks.agents.vlan;
  };

  # A trusted operator transfers closures over inbound SSH.
  host.autoUpgrade.claims.zoltar = {
    switch.cadence = "never";
    reboot.cadence = "never";
  };
}
