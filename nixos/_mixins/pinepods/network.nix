{ lib, pinepodsModel, ... }:
let
  inherit (pinepodsModel)
    cfg
    serviceAddress
    containerSubnet
    ollamaTunnelPort
    ;
  bridge = "podman-pinepods";
in
{
  config = lib.mkIf (cfg != null) {
    # Let stunnel bind before Podman creates its bridge and survive its removal.
    # An address outside the container subnet makes clients route through the gateway.
    networking.interfaces.lo.ipv4.addresses = [
      {
        address = serviceAddress;
        prefixLength = 32;
      }
    ];
    systemd.services.network-addresses-lo = {
      before = [ "stunnel.service" ];
      requiredBy = [ "stunnel.service" ];
    };
    networking.firewall.interfaces.${bridge}.allowedTCPPorts = [ ollamaTunnelPort ];

    environment.etc."containers/networks/pinepods.json".text = builtins.toJSON {
      name = "pinepods";
      id = builtins.hashString "sha256" "pinepods";
      driver = "bridge";
      network_interface = bridge;
      dns_enabled = true;
      subnets = [
        {
          subnet = containerSubnet;
          gateway = "10.89.42.1";
        }
      ];
      ipam_options.driver = "host-local";
    };
  };
}
