{
  addressFor,
  firewall,
  baseUrl,
  lan,
  lanDomain,
  reservations,
  site,
  staticRoutes,
  dnsRecords,
}:
let
  routes = map (route: {
    inherit (route) name destination distance;
    nextHop = addressFor route.nextHopHost;
  }) staticRoutes;

  # The reservation publishes the short name. LAN clients also need the
  # qualified name to resolve independently of the guest's DHCP lease.
  vlanRecords = map (hostname: {
    type = "A_RECORD";
    ttlSeconds = 300;
    domain = "${hostname}.${lanDomain}";
    ipv4Address = addressFor hostname;
  }) (builtins.attrNames (builtins.removeAttrs reservations (builtins.attrNames lan.reservations)));
  records =
    dnsRecords
    ++ vlanRecords
    ++ [
      {
        type = "A_RECORD";
        ttlSeconds = 300;
        domain = "unifi.${lanDomain}";
        ipv4Address = lan.gateway.address;
      }
    ];
  recordsByDomain = builtins.listToAttrs (
    map (record: {
      name = record.domain;
      value = record;
    }) records
  );
in
{
  UNIFI_INVENTORY_JSON = builtins.toJSON {
    inherit baseUrl site firewall;
    reservations = map (hostname: {
      inherit hostname;
      ip = reservations.${hostname}.address;
      mac = reservations.${hostname}.macAddress;
    }) (builtins.attrNames reservations);
    dnsRecords = builtins.attrValues recordsByDomain;
    staticRoutes = routes;
    dhcp = {
      range = lan.dhcp.range;
      domainName = lanDomain;
      domainSearch = [ lanDomain ];
      domainSearchOption = {
        code = 119;
        name = "DomainSearch";
        type = "text";
        signed = false;
        encoding = "text";
      };
      classlessStaticRoutes = routes ++ [
        {
          destination = "0.0.0.0/0";
          nextHop = lan.gateway.address;
        }
      ];
      classlessStaticRoutesOption = {
        code = 121;
        name = "ClasslessStaticRoutes";
        type = "text";
        signed = false;
        encoding = "text";
      };
      tftpServer = addressFor lan.netboot.host;
      bootfile = lan.netboot.bootFile;
    };
  };
}
