{
  config,
  fleetInventory,
  lib,
  pkgs,
  utils,
  ...
}:
let
  address = "127.0.0.1:18765";
  service = config.host.web.services.grafana-mcp;
  command = import ./command.nix {
    inherit address lib pkgs;
    allowedHost = service.internal.serverName;
    logHosts = builtins.attrNames (
      lib.filterAttrs (_: host: host.realm == "home" && host.platform == "nixos") fleetInventory.hosts
    );
  };

  token = key: unit: {
    inherit key;
    mode = "0400";
    restartUnits = [ unit ];
  };

  account = import ./account.nix {
    apiKeyFile = config.sops.secrets.grafanaApinixToken.path;
    hostHeader = config.services.grafana.settings.server.domain;
  };

  server = {
    assertions = [
      {
        assertion = service.public == null && service.internal.publicAliases == [ ];
        message = "Grafana MCP must not be exposed on public ingress.";
      }
    ];

    host.web.services.grafana-mcp = {
      upstream = "http://${address}";
      internal = {
        path = "= /mcp";
        proxyWebsockets = false;
        # Forward MCP headers explicitly so callers cannot supply Grafana credentials or overrides.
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

    sops.secrets = {
      grafanaApinixToken = token "grafana/apinix/token" "apinix-grafana.service";
      grafanaMcpClientToken = token "grafana/mcp/mmini_token" "grafana-mcp.service";
    };

    systemd.services.grafana-mcp = {
      description = "Read-only home Grafana MCP";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      requires = [ "sops-install-secrets.service" ];
      after = [
        "network-online.target"
        "sops-install-secrets.service"
        "nginx.service"
      ];
      environment = {
        GRAFANA_URL = "https://${config.services.grafana.settings.server.domain}";
        GRAFANA_ORG_ID = "1";
        GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE = "%d/grafana-service-token";
        MCP_GRAFANA_SERVER_TOKEN_FILE = "%d/mcp-client-token";
      };
      serviceConfig = {
        ExecStartPre = "${pkgs.coreutils}/bin/test -s %d/grafana-service-token";
        ExecStart = utils.escapeSystemdExecArgs (
          command ++ [ "--tls-ca-file=${config.host.pki.authority.rootCaCertificate}" ]
        );
        LoadCredential = [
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
in
{
  config = lib.mkIf (config.host.observability.server != null && config.host.realm == "home") (
    lib.mkMerge [
      account
      server
    ]
  );
}
