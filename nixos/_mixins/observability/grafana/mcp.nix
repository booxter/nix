{
  config,
  fleetInventory,
  lib,
  observabilityCatalog,
  pkgs,
  utils,
  ...
}:
let
  enabled = config.host.observability.server != null && config.host.realm == "home";
  port = 18765;
  address = "127.0.0.1:${toString port}";
  frontend = config.host.web.services.grafana-mcp.internal.serverName;
  logHosts = builtins.attrNames (
    lib.filterAttrs (_: host: host.realm == "home" && host.platform == "nixos") fleetInventory.hosts
  );
  isHome = name: fleetInventory.hosts.${name}.realm == "home";
  homeOnly =
    lib.all (node: node.labels.realm == "home") (builtins.attrValues observabilityCatalog.nodes)
    && lib.all (endpoint: endpoint.labels.realm == "home") observabilityCatalog.endpoints
    && lib.all (exporter: exporter.realm == "home") observabilityCatalog.proxmoxExporters
    && lib.all (source: isHome source.host) observabilityCatalog.blackboxSources
    && lib.all (entry: isHome entry.owner) fleetInventory.webServices.contributions;
  inherit (fleetInventory.observability) grafanaUids;
  localUrl = port: "http://127.0.0.1:${toString port}";
  allowedSources = {
    ${grafanaUids.prometheus} = localUrl config.host.observability.prometheus.server.port;
    ${grafanaUids.loki} = localUrl config.host.observability.loki.server.port;
    ${grafanaUids.alertmanager} = localUrl config.host.observability.alertmanager.port;
    ${grafanaUids.tempo} = localUrl config.services.tempo.settings.server.http_listen_port;
  };
  provisionedSources = config.services.grafana.provision.datasources.settings.datasources;
  command = import ./mcp-server.nix {
    inherit
      address
      lib
      logHosts
      pkgs
      ;
    allowedHost = frontend;
    grafanaCaFile = config.host.pki.authority.rootCaCertificate;
  };
in
{
  config = lib.mkIf enabled {
    assertions = [
      {
        assertion = homeOnly;
        message = "Grafana MCP must not share a Prometheus catalog with non-home hosts.";
      }
      {
        assertion =
          lib.sort builtins.lessThan (map (source: source.uid) provisionedSources)
          == builtins.attrNames allowedSources
          && lib.all (
            source: (source.orgId or 1) == 1 && source.url == allowedSources.${source.uid}
          ) provisionedSources;
        message = "Grafana MCP's Viewer account requires the existing home-only Grafana data sources.";
      }
      {
        assertion =
          config.host.web.services.grafana-mcp.public == null
          && config.host.web.services.grafana-mcp.internal.publicAliases == [ ];
        message = "Grafana MCP must not be exposed on public ingress.";
      }
    ];

    host.web.services.grafana-mcp = {
      upstream = "http://${address}";
      internal = {
        path = "= /mcp";
        clientAuth = "none";
        proxyWebsockets = false;
        locationExtraConfig = ''
          proxy_http_version 1.1;
          proxy_pass_request_headers off;
          proxy_set_header Connection "";
          proxy_set_header Authorization $http_authorization;
          proxy_set_header Content-Type $http_content_type;
          proxy_set_header Accept $http_accept;
          proxy_set_header Origin $http_origin;
          proxy_set_header MCP-Protocol-Version $http_mcp_protocol_version;
          proxy_set_header Mcp-Session-Id $http_mcp_session_id;
          proxy_set_header Last-Event-ID $http_last_event_id;
          proxy_buffering off;
          proxy_read_timeout 120s;
          client_max_body_size 128k;
          limit_except GET POST DELETE {
            deny all;
          }
        '';
      };
    };

    sops.secrets.grafanaMcpServiceToken = {
      key = "grafana/mcp/service_account_token";
      mode = "0400";
      restartUnits = [ "grafana-mcp.service" ];
    };
    sops.secrets.grafanaMcpClientToken = {
      key = "grafana/mcp/mmini_token";
      mode = "0400";
      restartUnits = [ "grafana-mcp.service" ];
    };

    systemd.services.grafana-mcp = {
      description = "Read-only home Grafana MCP";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      requires = [ "sops-install-secrets.service" ];
      after = [
        "network-online.target"
        "sops-install-secrets.service"
        "grafana.service"
        "nginx.service"
      ];
      environment = {
        GRAFANA_URL = "https://grafana.${config.host.network.lanDomain}";
        GRAFANA_ORG_ID = "1";
        GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE = "%d/grafana-service-token";
        MCP_GRAFANA_SERVER_TOKEN_FILE = "%d/mcp-client-token";
      };
      serviceConfig = {
        ExecStartPre = "${pkgs.coreutils}/bin/test -s %d/grafana-service-token";
        ExecStart = utils.escapeSystemdExecArgs command;
        LoadCredential = [
          "grafana-service-token:${config.sops.secrets.grafanaMcpServiceToken.path}"
          "mcp-client-token:${config.sops.secrets.grafanaMcpClientToken.path}"
        ];
        DynamicUser = true;
        NoNewPrivileges = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        RestrictAddressFamilies = [
          "AF_UNIX"
          "AF_INET"
          "AF_INET6"
        ];
        UMask = "0077";
        Restart = "on-failure";
        RestartSec = "5s";
      };
    };
  };
}
