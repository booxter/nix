{ lib, ... }:
let
  clientType = lib.types.submodule (
    { name, ... }:
    {
      options = {
        activate = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Load credentials on the seats. Disable while awaiting the first SSO login.";
        };
        owner = lib.mkOption {
          type =
            with lib.types;
            either nonEmptyStr (submodule {
              options = {
                username = lib.mkOption {
                  type = strMatching "bot-[a-zA-Z0-9_.-]+";
                  default = "bot-${name}";
                };
                name = lib.mkOption { type = nonEmptyStr; };
              };
            });
          description = "Personal Vikunja username or a managed bot definition.";
        };
        seats = lib.mkOption {
          type = with lib.types; attrsOf nonEmptyStr;
          default = { };
          description = "Local user receiving this client's MCP credentials on each host.";
        };
        token = {
          title = lib.mkOption {
            type = lib.types.nonEmptyStr;
            default = name;
            description = "Title of the managed API token.";
          };
          permissions = lib.mkOption {
            type = with lib.types; attrsOf (listOf nonEmptyStr);
            description = "API token scopes, including mcp.access.";
          };
          expiresAt = lib.mkOption {
            type = lib.types.nonEmptyStr;
            description = "Token expiry as an ISO 8601 timestamp with a timezone.";
          };
        };
      };
    }
  );
in
{
  options.clients = lib.mkOption {
    type = lib.types.attrsOf clientType;
    default = { };
    description = "MCP clients managed with the vikunja-provision app.";
  };
}
