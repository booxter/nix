{
  config,
  fleetInventory,
  lib,
}:
let
  serverFor = hostName: server: {
    inherit hostName;
    inherit (server) defaultCache endpoint;
    caches = lib.mapAttrs (cacheName: cache: {
      inherit cacheName;
      authenticated = cache.authenticated or (!(cache.public or false));
      endpoint =
        if !config.host.trusted && server.realm == config.host.realm && cache ? readOnlyPort then
          "${cache.endpoint}:${toString cache.readOnlyPort}"
        else
          cache.endpoint or server.endpoint;
      public = cache.public or false;
      trustedPublicKey = cache.trustedPublicKey or null;
    }) server.caches;
  };
  realmCandidates = lib.filterAttrs (
    _: server: config.host.trusted && server.realm == config.host.realm
  ) fleetInventory.atticServers;
  publicCandidates = removeAttrs fleetInventory.atticServers (builtins.attrNames realmCandidates);
  realmServers = lib.mapAttrs serverFor realmCandidates;
  publicServers = lib.mapAttrs (
    hostName: server:
    let
      normalized = serverFor hostName server;
    in
    normalized // { caches = lib.filterAttrs (_: cache: cache.public) normalized.caches; }
  ) publicCandidates;
in
{
  inherit publicServers realmServers;
}
