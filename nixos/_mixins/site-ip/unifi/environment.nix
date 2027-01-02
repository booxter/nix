{
  addressFor,
  agentNetwork,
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

  records = dnsRecords ++ [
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
    inherit baseUrl site agentNetwork;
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
