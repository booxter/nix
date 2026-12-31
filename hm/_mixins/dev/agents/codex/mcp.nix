{
  config,
  lib,
  osConfig,
}:
let
  mcps = import ../mcp.nix { inherit config lib osConfig; };
  inherit (mcps) stdioServers httpServers resolveValue;
  privateHeaders = server: lib.filterAttrs (_: builtins.isAttrs) server.headers;
  variable = name: header: lib.toUpper (lib.replaceStrings [ "-" ] [ "_" ] "${name}_${header}");
  renderStdio =
    server:
    {
      inherit (server) command;
    }
    // lib.optionalAttrs ((server.args or [ ]) != [ ]) { inherit (server) args; }
    // lib.optionalAttrs ((server.env or { }) != { }) { inherit (server) env; };
  renderHttp =
    name: server:
    let
      clientId = mcps.clientIdFor "codex" server;
      private = privateHeaders server;
      public = removeAttrs server.headers (builtins.attrNames private);
    in
    {
      default_tools_approval_mode = "writes";
      url = resolveValue server.url;
    }
    // lib.optionalAttrs (public != { }) {
      http_headers = lib.mapAttrs (_: resolveValue) public;
    }
    // lib.optionalAttrs (private != { }) {
      env_http_headers = lib.mapAttrs (header: _: variable name header) private;
    }
    // lib.optionalAttrs (server.startupTimeoutSec != null) {
      startup_timeout_sec = server.startupTimeoutSec;
    }
    // lib.optionalAttrs (server.oauth != null) {
      auth = "oauth";
    }
    // lib.optionalAttrs (clientId != null) {
      oauth.client_id = resolveValue clientId;
    };
in
{
  inherit (mcps) instructions;
  settings = lib.mapAttrs (_: renderStdio) stdioServers // lib.mapAttrs renderHttp httpServers;
  environment = lib.concatMapAttrs (
    name: server:
    lib.mapAttrs' (header: value: lib.nameValuePair (variable name header) (resolveValue value)) (
      privateHeaders server
    )
  ) httpServers;
  # Codex only supports environment references for headers.
  needsTemplate = lib.any (
    server: builtins.isAttrs server.url || builtins.isAttrs (mcps.clientIdFor "codex" server)
  ) (builtins.attrValues httpServers);
}
