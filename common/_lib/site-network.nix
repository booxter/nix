{
  config,
  pending ? [ ],
}:
let
  site = config.host.site;
  networks = builtins.attrValues site.networks;
  tagged = removeAttrs (builtins.foldl' (
    result: network: result // network.reservations
  ) { } networks) pending;
  reservations = site.lan.reservations // tagged;
  addressFor =
    hostName:
    let
      reservation = reservations.${hostName} or (throw "unknown site host '${hostName}'");
    in
    reservation.address;
in
{
  inherit addressFor reservations;
  taggedDnsRecords = map (name: {
    type = "A_RECORD";
    domain = "${name}.${config.host.network.lanDomain}";
    ipv4Address = addressFor name;
    ttlSeconds = 300;
  }) (builtins.attrNames tagged);
}
