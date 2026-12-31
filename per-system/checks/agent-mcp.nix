{ lib, pkgs }:
let
  osConfig.sops.placeholder = {
    authorization = "<authorization>";
    clientId = "<client-id>";
  };
  evaluated = lib.evalModules {
    specialArgs = { inherit osConfig pkgs; };
    modules = [
      ../../hm/_mixins/dev/agents/mcp-options.nix
      {
        host.hm.dev.agents.mcp.httpServers = {
          authenticated = {
            url = "https://example.test/mcp";
            bearerTokenSecret = "authorization";
          };
          public.url = "https://public.example.test/mcp";
          oauth = {
            url = "https://oauth.example.test/mcp";
            oauth.clientIds.codex.secret = "clientId";
          };
        };
      }
    ];
  };
  inherit (evaluated) config;
  mcps = import ../../hm/_mixins/dev/agents/mcp.nix { inherit config lib osConfig; };
  codex = import ../../hm/_mixins/dev/agents/codex/mcp.nix { inherit config lib osConfig; };
  claude = import ../../hm/_mixins/dev/agents/claude/mcp.nix { inherit lib mcps; };
in
assert lib.assertMsg (
  lib.sort builtins.lessThan mcps.requiredSecrets == [
    "authorization"
    "clientId"
  ]
) "HTTP MCP tokens must join the runtime SOPS secret set";
assert lib.assertMsg (
  claude.authenticated.headers.Authorization == "Bearer <authorization>"
  && !(codex.settings.authenticated ? env_http_headers)
  && !(codex.settings.authenticated ? http_headers)
  && codex.environment.${codex.settings.authenticated.bearer_token_env_var} == "<authorization>"
) "Codex must resolve the raw token on the executor and Claude must send a bearer header";
assert lib.assertMsg (
  !(codex.settings.public ? bearer_token_env_var) && !(claude.public ? headers)
) "Public HTTP MCP servers must not receive credentials";
assert lib.assertMsg (
  codex.needsTemplate && codex.settings.oauth.oauth.client_id == "<client-id>"
) "Bearer token support must preserve OAuth client configuration";
pkgs.runCommand "agent-mcp" { } ''
  touch "$out"
''
