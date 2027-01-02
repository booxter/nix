{ config }:
let
  site = config.host.site;
  reservations = builtins.foldl' (
    result: network: result // network.reservations
  ) site.lan.reservations (builtins.attrValues site.networks);
  addressFor =
    hostName:
    let
      reservation = reservations.${hostName} or (throw "unknown site host '${hostName}'");
    in
    reservation.address;
in
{
  inherit addressFor reservations;
}
