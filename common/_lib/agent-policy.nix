{ site }:
let
  inherit (site.networks) agents;
  telemetry = import ../../inventory/telemetry.nix;
  monitor = site.lan.reservations.fana.address;
  workstation = agents.reservations.zoltar.address;
  gateway = agents.gateway.address;
  agent = {
    zone = "Agents";
    address = workstation;
  };
  fana = {
    zone = "Internal";
    address = monitor;
  };
  router = {
    zone = "Gateway";
    address = gateway;
  };
  scrapePorts = [
    9100
    13232
    telemetry.tunnel.port
  ];
  # The workstation has no trace producer.
  ingestionPorts = [ telemetry.loki.port ];
  allow = name: source: destination: protocol: ports: {
    inherit
      name
      source
      destination
      protocol
      ports
      ;
  };
in
{
  inherit
    monitor
    workstation
    gateway
    scrapePorts
    ingestionPorts
    ;
  lan = site.lan.cidr;
  inherit (agents) cidr vlan;

  # Only these NEW flows are allowed. Match the ingress zone as well
  # as addresses, after DNAT. Replies must belong to an established flow.
  allowNew = [
    (allow "operator" {
      zone = "Internal";
      address = site.lan.cidr;
    } agent "tcp" [ 22 ])
    (allow "metrics" fana agent "tcp" scrapePorts)
    (allow "ingestion" agent fana "tcp" ingestionPorts)
    (allow "dns-tcp" agent router "tcp" [ 53 ])
    (allow "dns-udp" agent router "udp" [ 53 ])
  ];
  dhcp = {
    client = 68;
    server = 67;
  };

  # Internet egress (including NTP) is limited to the external zone.
  # Exclude special-use ranges even if an upstream router can reach them.
  nonPublic = [
    "0.0.0.0/8"
    "10.0.0.0/8"
    "100.64.0.0/10"
    "127.0.0.0/8"
    "169.254.0.0/16"
    "172.16.0.0/12"
    "192.0.0.0/24"
    "192.0.2.0/24"
    "192.88.99.0/24"
    "192.168.0.0/16"
    "198.18.0.0/15"
    "198.51.100.0/24"
    "203.0.113.0/24"
    "224.0.0.0/3"
  ];
}
