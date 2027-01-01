{
  address,
  allowedHost,
  lib,
  logHosts,
  pkgs,
}:
let
  hosts = lib.concatMapStringsSep "|" lib.escapeRegex logHosts;
in
assert logHosts != [ ];
[
  (lib.getExe pkgs.mcp-grafana-token-file)
  "--transport=streamable-http"
  "--address=${address}"
  "--allowed-hosts=${allowedHost}"
  "--allowed-origins="
  "--grafana-timeout=30s"
  "--usage-stats=disabled"

  "--enabled-tools=prometheus,loki"
  "--disable-write"
  "--disable-api"
  "--allow-grafana-url-override=false"
  "--allow-cross-origin-redirects=false"
  "--dynamic-multi-org=false"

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
]
