{
  address,
  allowedHost,
  grafanaCaFile ? null,
  lib,
  logHosts,
  pkgs,
}:
let
  hosts = lib.concatStringsSep "|" (map lib.escapeRegex logHosts);
  args = [
    "--transport=streamable-http"
    ("--address=" + address)
    ("--allowed-hosts=" + allowedHost)
    "--allowed-origins="
    "--enabled-tools=prometheus,loki"
    "--disable-write"
    "--disable-api"
    "--allow-grafana-url-override=false"
    "--allow-cross-origin-redirects=false"
    "--dynamic-multi-org=false"
    "--usage-stats=disabled"
    "--loki-enforced-matchers=host=~${builtins.toJSON hosts}"
    "--loki-label-enumeration-fallback=reject"
    "--max-loki-log-limit=100"
    "--loki-guardrail-mode=enforce"
    "--loki-guardrail-max-range=24h"
    "--loki-guardrail-max-bytes=1073741824"
    "--loki-guardrail-on-estimate-failure=block"
    "--prometheus-guardrail-mode=enforce"
    "--prometheus-guardrail-max-range=168h"
    "--prometheus-guardrail-max-points=2000"
    "--grafana-timeout=30s"
  ]
  ++ lib.optional (grafanaCaFile != null) "--tls-ca-file=${toString grafanaCaFile}";
in
assert logHosts != [ ];
pkgs.writeShellScript "start-grafana-mcp" ''
  set -euo pipefail
  export GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE="$CREDENTIALS_DIRECTORY/grafana-service-token"
  test -s "$GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE"
  MCP_GRAFANA_SERVER_TOKEN=$(<"$CREDENTIALS_DIRECTORY/mcp-client-token")
  # The upstream server otherwise starts without auth when its token is empty.
  if ! [[ "$MCP_GRAFANA_SERVER_TOKEN" =~ ^[0-9a-f]{64}$ ]]; then
    echo "Grafana MCP requires a 32-byte hex caller token" >&2
    exit 1
  fi
  export MCP_GRAFANA_SERVER_TOKEN
  exec ${lib.getExe pkgs.mcp-grafana} ${lib.escapeShellArgs args}
''
