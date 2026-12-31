{
  config,
  fleetInventory,
  lib,
  outputs,
  ...
}:
let
  hostname = config.networking.hostName;
  declarations = import ../../../apps/vikunja-provision/declarations.nix {
    inherit fleetInventory lib;
    inherit (outputs) nixosConfigurations;
  };
  seatsFor =
    host: bots:
    let
      service = outputs.nixosConfigurations.${host}.config.host.vikunja;
      local = lib.filterAttrs (_: bot: builtins.hasAttr hostname bot.seats) bots;
    in
    lib.mapAttrsToList (name: bot: {
      inherit host;
      user = service.bots.${name}.seats.${hostname};
      server = {
        url = "${lib.removeSuffix "/" bot.server}/api/v2/mcp";
        headers.Authorization.secret = bot.seats.${hostname}.key;
      };
    }) local;
  seats = lib.concatLists (lib.mapAttrsToList seatsFor declarations);
in
{
  assertions = map (
    seat:
    let
      programs = config.home-manager.users.${seat.user}.programs;
    in
    {
      assertion = programs.codex.enable || programs.claude-code.enable;
      message = "Vikunja MCP seat ${seat.user}@${hostname} must enable Codex or Claude.";
    }
  ) seats;

  # Codex shares the server name across users, but each gets their own header.
  home-manager.users = lib.mkMerge (
    map (seat: {
      ${seat.user}.host.hm.dev.agents.mcp.httpServers."vikunja-${seat.host}-agents" = seat.server;
    }) seats
  );
}
