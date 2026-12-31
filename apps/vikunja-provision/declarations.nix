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
    cfg != null && cfg.bots != { }
  ) nixosConfigurations;
in
lib.mapAttrs (
  host: configuration:
  lib.mapAttrs (
    name: bot:
    assert lib.assertMsg (builtins.all (seat: builtins.hasAttr seat fleetInventory.hosts) (
      builtins.attrNames bot.seats
    )) "Vikunja bot ${host}/${name} references an unknown seat";
    {
      server = configuration.config.services.vikunja.settings.service.publicurl;
      bot = {
        inherit (bot) username;
        name = bot.displayName;
      };
      token = {
        inherit (bot.token) title permissions;
        expires_at = bot.token.expiresAt;
      };
      state = {
        inherit host;
        realm = fleetInventory.hosts.${host}.realm;
        key = "agents/vikunja/${host}/${name}/credentials";
      };
      seats = lib.mapAttrs (seat: _: {
        realm = fleetInventory.hosts.${seat}.realm;
        key = "agents/vikunja/${host}/${name}/authorization";
      }) bot.seats;
    }
  ) configuration.config.host.vikunja.bots
) hosts
