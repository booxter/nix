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
    host: clients:
    let
      service = outputs.nixosConfigurations.${host}.config.host.vikunja;
      local = lib.filterAttrs (_: client: builtins.hasAttr hostname client.seats) clients;
    in
    lib.mapAttrsToList (
      name: client:
      let
        baseUrl = lib.removeSuffix "/" client.server;
      in
      {
        inherit host;
        user = service.clients.${name}.seats.${hostname};
        server = {
          url = "${baseUrl}/api/v2/mcp";
          bearerTokenSecret = client.seats.${hostname}.key;
          instructions = ''
            Use ${baseUrl}/tasks/<id> for Vikunja task links.
            Ignore the hostname in JSON schema URLs.
          '';
        };
      }
    ) local;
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

  # Codex shares the server name across users, but each gets their own token.
  home-manager.users = lib.mkMerge (
    map (seat: {
      ${seat.user}.host.hm.dev.agents.mcp.httpServers."vikunja-${seat.host}-agents" = seat.server;
    }) seats
  );
}
