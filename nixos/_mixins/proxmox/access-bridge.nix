{
  config,
  lib,
  pkgs,
  ...
}:
let
  vlan = config.host.proxmox.accessVlan;
  bridge = "vmbr${toString vlan}";
  uplink = "vlan${toString vlan}";
  # Proxmox gives untagged taps a trunk on VLAN-aware bridges. Terminate
  # the tag on the physical NIC and give the guest a plain access port.
  rules = pkgs.writeText "access-bridge.nft" ''
    destroy table bridge proxmox_access
    table bridge proxmox_access {
      chain ingress {
        type filter hook prerouting priority -300; policy accept;
        meta ibrname { "vmbr0", "${bridge}" } ether type { 0x8100, 0x88a8 } drop
        meta ibrname "${bridge}" ether type != { ip, arp } drop
      }
      chain input {
        type filter hook input priority filter; policy accept;
        meta ibrname "${bridge}" drop
      }
      chain forward {
        type filter hook forward priority filter; policy accept;
        meta ibrname "${bridge}" iifname != "${uplink}" oifname != "${uplink}" drop
      }
    }
  '';
  load = "${lib.getExe pkgs.nftables} -f ${rules}";
  layer2 = {
    networkConfig = {
      LinkLocalAddressing = "no";
      IPv6AcceptRA = false;
    };
    linkConfig.RequiredForOnline = false;
  };
in
{
  options.host.proxmox.accessVlan = lib.mkOption {
    type = with lib.types; nullOr (ints.between 2 4094);
    default = null;
    internal = true;
  };

  config = lib.mkIf (vlan != null) {
    services.proxmox-ve.bridges = [ bridge ];
    systemd.network = {
      networks."10-lan".networkConfig.VLAN = [ uplink ];
      netdevs."10-access-vlan" = {
        netdevConfig = {
          Name = uplink;
          Kind = "vlan";
        };
        vlanConfig.Id = vlan;
      };
      netdevs."10-access-bridge".netdevConfig = {
        Name = bridge;
        Kind = "bridge";
      };
      networks."10-access-vlan" = lib.recursiveUpdate layer2 {
        matchConfig.Name = uplink;
        networkConfig.Bridge = bridge;
      };
      networks."10-access-bridge" = layer2 // {
        matchConfig.Name = bridge;
      };
    };

    # Keep the existing host firewall backend. Replace bridge rules atomically.
    systemd.services.proxmox-access = {
      requiredBy = [ "systemd-networkd.service" ];
      before = [ "systemd-networkd.service" ];
      after = [ "systemd-modules-load.service" ];
      unitConfig.DefaultDependencies = false;
      reloadIfChanged = true;
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = load;
        ExecReload = load;
      };
    };
  };
}
