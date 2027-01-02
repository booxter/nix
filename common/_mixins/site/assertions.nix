{ config, lib, ... }:
let
  cfg = config.host.site;
  ip = import ../../_lib/ipv4.nix { inherit lib; };
  tagged = builtins.attrValues cfg.networks;
  networks = [ cfg.lan ] ++ tagged;
  reservations = lib.concatMap (network: builtins.attrValues network.reservations) networks;
  names = lib.concatMap (network: builtins.attrNames network.reservations) networks;
  unique = values: builtins.length values == builtins.length (lib.unique values);
  routes = builtins.attrValues config.host.wireguard.networks;
  overlaps = a: b: ip.inCidr a.cidr (builtins.head (lib.splitString "/" b.cidr));
  validNetwork =
    network:
    let
      inherit (network.dhcp.range) start end;
      gateway = network.gateway.address;
      addresses = map (r: r.address) (builtins.attrValues network.reservations);
    in
    lib.all (ip.inCidr network.cidr) (
      [
        gateway
        start
        end
      ]
      ++ addresses
    )
    && !(builtins.elem gateway addresses)
    && ip.ipv4ToInt start <= ip.ipv4ToInt end;
in
{
  config.assertions = [
    {
      assertion = cfg.policies.backups.maxUploadMbit <= cfg.uplink.uploadMbit;
      message = "site '${cfg.name}' backup policy must not exceed its upload capacity";
    }
    {
      assertion = cfg.policies.downloaders.maxDownloadMbit <= cfg.uplink.downloadMbit;
      message = "site '${cfg.name}' downloader policy must not exceed its download capacity";
    }
    {
      assertion = unique (map (r: r.address) reservations);
      message = "site '${cfg.name}' reservation addresses must be unique";
    }
    {
      assertion = unique (map (r: lib.toLower r.macAddress) reservations);
      message = "site '${cfg.name}' reservation MAC addresses must be unique";
    }
    {
      assertion = unique names && unique (map (network: network.vlan) tagged);
      message = "site '${cfg.name}' host names and VLAN numbers must be unique";
    }
    {
      assertion = lib.all validNetwork networks;
      message = "site '${cfg.name}' gateways, DHCP ranges and reservations must belong to their subnet";
    }
    {
      assertion = lib.all (
        network:
        builtins.length (
          builtins.filter (other: overlaps network other || overlaps other network) (networks ++ routes)
        ) == 1
      ) networks;
      message = "site '${cfg.name}' networks must not overlap each other or WireGuard routes";
    }
  ];
}
