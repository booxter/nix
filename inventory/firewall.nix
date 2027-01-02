{ atticServers, site }:
let
  inherit (site.networks) agents;
  telemetry = import ./telemetry.nix;
  zoltar = {
    zone = "Nix Agents";
    address = agents.reservations.zoltar.address;
  };
  fana = {
    zone = "Internal";
    address = site.lan.reservations.fana.address;
  };
  beast = {
    zone = "Internal";
    address = site.lan.reservations.beast.address;
  };
  router = {
    zone = "Gateway";
    address = agents.gateway.address;
  };
  scrapePorts = [
    9100
    13232
    telemetry.tunnel.port
  ];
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
  networks.agents = {
    inherit (zoltar) zone;
    internet = [ zoltar.address ];
  };

  # Only these NEW flows are allowed. Match the ingress zone as well
  # as addresses, after DNAT. Replies must belong to an established flow.
  allowNew = [
    (allow "operator" {
      zone = "Internal";
      address = site.lan.cidr;
    } zoltar "tcp" [ 22 ])
    (allow "metrics" fana zoltar "tcp" scrapePorts)
    (allow "ingestion" zoltar fana "tcp" [ telemetry.loki.port ])
    (allow "attic" zoltar beast "tcp" [ atticServers.beast.caches.github.readOnlyPort ])
    (allow "dns-tcp" zoltar router "tcp" [ 53 ])
    (allow "dns-udp" zoltar router "udp" [ 53 ])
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
