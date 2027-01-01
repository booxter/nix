{
  config,
  fleetInventory,
  lib,
  observabilityCatalog,
}:
let
  service = config.host.web.services.grafana-mcp;
  inherit (config.host) observability;
  inherit (fleetInventory.observability) grafanaUids;

  # Grafana Viewers can query every data source in their organization.
  # Keep this allowlist independent of the provisioned list.
  localUrl = port: "http://127.0.0.1:${toString port}";
  allowed = {
    ${grafanaUids.prometheus} = localUrl observability.prometheus.server.port;
    ${grafanaUids.loki} = localUrl observability.loki.server.port;
    ${grafanaUids.alertmanager} = localUrl observability.alertmanager.port;
    ${grafanaUids.tempo} = localUrl config.services.tempo.settings.server.http_listen_port;
  };
  inherit (config.services.grafana.provision.datasources.settings) datasources;
  allowedSource = source: (source.orgId or 1) == 1 && source.url == allowed.${source.uid};

  # The Prometheus tools can query the entire catalog.
  inherit (observabilityCatalog)
    nodes
    endpoints
    proxmoxExporters
    blackboxSources
    ;
  homeHost = name: fleetInventory.hosts.${name}.realm == "home";
  homeTarget = target: target.labels.realm == "home";
in
[
  {
    assertion = service.public == null && service.internal.publicAliases == [ ];
    message = "Grafana MCP must not be exposed on public ingress.";
  }
  {
    assertion =
      lib.sort builtins.lessThan (map (source: source.uid) datasources) == builtins.attrNames allowed
      && lib.all allowedSource datasources;
    message = "Grafana MCP requires only the approved local data sources in Grafana org 1.";
  }
  {
    assertion =
      lib.all homeTarget (builtins.attrValues nodes)
      && lib.all homeTarget endpoints
      && lib.all (exporter: exporter.realm == "home") proxmoxExporters
      && lib.all (source: homeHost source.host) blackboxSources
      && lib.all (entry: homeHost entry.owner) fleetInventory.webServices.contributions;
    message = "Grafana MCP must not share a Prometheus catalog with non-home hosts.";
  }
]
