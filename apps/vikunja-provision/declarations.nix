{
  fleetInventory,
  lib,
  nixosConfigurations,
}:
let
  hosts = lib.filterAttrs (
    _: configuration:
    let
      cfg = configuration.config.host.vikunja;
    in
    cfg != null && cfg.clients != { }
  ) nixosConfigurations;
in
lib.mapAttrs (
  host: configuration:
  lib.mapAttrs (
    name: client:
    assert lib.assertMsg (builtins.all (seat: builtins.hasAttr seat fleetInventory.hosts) (
      builtins.attrNames client.seats
    )) "Vikunja client ${host}/${name} references an unknown seat";
    {
      server = configuration.config.services.vikunja.settings.service.publicurl;
      inherit (client) owner;
      token = {
        inherit (client.token) title permissions;
        expires_at = client.token.expiresAt;
      };
      state = {
        inherit host;
        realm = fleetInventory.hosts.${host}.realm;
        key = "agents/vikunja/${host}/${name}/credentials";
      };
      seats = lib.mapAttrs (seat: _: {
        realm = fleetInventory.hosts.${seat}.realm;
        key = "agents/vikunja/${host}/${name}/authorization";
      }) client.seats;
    }
  ) configuration.config.host.vikunja.clients
) hosts
