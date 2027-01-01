{
  config,
  fleetInventory,
  lib,
  observabilityCatalog,
  pkgs,
  ...
}:
let
  cfg = config.host.observability.grafana;
  serverEnabled = config.host.observability.server != null;
  grafanaHost = "grafana.${config.host.network.lanDomain}";
  oidcClient = config.host.sso.oidc.clients.grafana;
  oidcScopes = config.host.sso.oidc.baseScopes;
  alertmanagerPort = config.host.observability.alertmanager.port;
  prometheusPort = config.host.observability.prometheus.server.port;
  lokiPort = config.host.observability.loki.server.port;
  tempoPort = config.services.tempo.settings.server.http_listen_port;
  inherit (fleetInventory.observability) grafanaUids;
  dashboardManifest = {
    dataSources = {
      prometheus = {
        type = "prometheus";
        uid = grafanaUids.prometheus;
      };
      loki = {
        type = "loki";
        uid = grafanaUids.loki;
      };
    };
    hosts = builtins.attrValues observabilityCatalog.dashboards;
    network.internet = {
      ingress = {
        capacityMbit = config.host.site.uplink.downloadMbit;
        targetMbit = config.host.site.policies.downloaders.maxDownloadMbit;
      };
      egress = {
        capacityMbit = config.host.site.uplink.uploadMbit;
        targetMbit = config.host.site.policies.backups.maxUploadMbit;
      };
    };
  };
  dashboardConfig = pkgs.writeText "grafana-dashboard-config.json" (
    builtins.toJSON dashboardManifest
  );
  dashboardGenerator = pkgs.callPackage ./dashboard-generator/package.nix { };
  dashboardDirectory = pkgs.runCommandLocal "fana-grafana-dashboards" { } ''
    mkdir "$out"
    ${lib.getExe dashboardGenerator} --config ${dashboardConfig} --output "$out"
  '';
in
{
  imports = [ ./mcp.nix ];

  options.host.observability.grafana = {
    port = lib.mkOption {
      type = lib.types.port;
      default = 3000;
      readOnly = true;
      internal = true;
      description = "Loopback Grafana HTTP port.";
    };
  };

  config = lib.mkIf serverEnabled {
    host.web.services.grafana.auth = {
      oidcRegistration = {
        displayName = "Grafana";
        originUrls = [ "https://${grafanaHost}/login/generic_oauth" ];
        originLanding = "https://${grafanaHost}/";
        scopeMaps = {
          "grafana-admins" = oidcScopes;
          "grafana-viewers" = oidcScopes;
        };
        claimMaps.grafana_role.valuesByGroup = {
          "grafana-admins" = [ "admin" ];
          "grafana-viewers" = [ "viewer" ];
        };
        secret = {
          sopsKey = "grafana/oidc/client_secret";
          name = "grafanaOidcClientSecret";
          owner = "grafana";
          group = "grafana";
          restartUnits = [ "grafana.service" ];
        };
      };
    };

    sops.secrets.grafanaSecretKey = {
      key = "grafana/secret_key";
      owner = "grafana";
      group = "grafana";
      mode = "0400";
    };
    sops.secrets.grafanaAdminPassword = {
      key = "grafana/admin_password";
      owner = "grafana";
      group = "grafana";
      mode = "0400";
    };
    services.grafana = {
      enable = true;
      declarativePlugins = with pkgs.grafanaPlugins; [
        prometheus
        loki
        tempo
      ];
      settings = {
        database = {
          # Reduce transient SQLITE_BUSY failures during concurrent dashboard refreshes.
          wal = true;
          query_retries = 5;
          transaction_retries = 10;
        };
        server = {
          http_addr = "127.0.0.1";
          http_port = cfg.port;
          domain = grafanaHost;
          enforce_domain = true;
          root_url = "https://${grafanaHost}/";
        };
        security = {
          admin_user = "admin";
          admin_password = "$__file{${config.sops.secrets.grafanaAdminPassword.path}}";
          secret_key = "$__file{${config.sops.secrets.grafanaSecretKey.path}}";
        };
        auth = {
          disable_login_form = true;
        };
        "auth.basic" = {
          enabled = false;
        };
        "auth.generic_oauth" = {
          enabled = true;
          name = "SSO";
          icon = "signin";
          allow_sign_up = true;
          auto_login = false;
          client_id = oidcClient.clientId;
          client_secret = "$__file{${oidcClient.secret.path}}";
          scopes = lib.concatStringsSep " " oidcClient.baseScopes;
          auth_url = oidcClient.authorizationUrl;
          token_url = oidcClient.tokenUrl;
          api_url = oidcClient.userinfoUrl;
          auth_style = "InHeader";
          use_pkce = true;
          use_refresh_token = false;
          validate_id_token = true;
          jwk_set_url = oidcClient.jwksUrl;
          login_attribute_path = "preferred_username";
          name_attribute_path = "name";
          email_attribute_path = "email";
          role_attribute_path = "contains(grafana_role[*], 'admin') && 'GrafanaAdmin' || contains(grafana_role[*], 'viewer') && 'Viewer' || 'None'";
          role_attribute_strict = true;
          allow_assign_grafana_admin = true;
          skip_org_role_sync = false;
        };
        analytics = {
          reporting_enabled = false;
          check_for_updates = false;
          check_for_plugin_updates = false;
        };
      };
      provision = {
        enable = true;
        datasources.settings = {
          apiVersion = 1;
          datasources = [
            {
              name = "Prometheus";
              uid = grafanaUids.prometheus;
              type = "prometheus";
              access = "proxy";
              url = "http://127.0.0.1:${toString prometheusPort}";
              isDefault = true;
              jsonData = {
                timeInterval = config.services.prometheus.globalConfig.scrape_interval;
                manageAlerts = true;
                alertmanagerUid = grafanaUids.alertmanager;
              };
              editable = false;
            }
            {
              name = "Alertmanager";
              uid = grafanaUids.alertmanager;
              type = "alertmanager";
              access = "proxy";
              url = "http://127.0.0.1:${toString alertmanagerPort}";
              jsonData = {
                implementation = "prometheus";
                handleGrafanaManagedAlerts = false;
              };
              editable = false;
            }
            {
              name = "Loki";
              uid = grafanaUids.loki;
              type = "loki";
              access = "proxy";
              url = "http://127.0.0.1:${toString lokiPort}";
              jsonData = {
                manageAlerts = false;
                derivedFields = [
                  {
                    name = "TraceID";
                    matcherRegex = ''"trace_id":"([a-f0-9]{32})"'';
                    datasourceUid = grafanaUids.tempo;
                    url = "$\${__value.raw}";
                    urlDisplayLabel = "View trace";
                  }
                ];
              };
              editable = false;
            }
            {
              name = "Tempo";
              uid = grafanaUids.tempo;
              type = "tempo";
              access = "proxy";
              url = "http://127.0.0.1:${toString tempoPort}";
              editable = false;
              jsonData.tracesToLogsV2 = {
                datasourceUid = grafanaUids.loki;
                spanStartTimeShift = "-1m";
                spanEndTimeShift = "1m";
                customQuery = true;
                query = ''{job="systemd-journal", systemd_unit="repairr.service"} | json | trace_id = "$''${__trace.traceId}"'';
              };
            }
          ];
        };
        dashboards.settings = {
          apiVersion = 1;
          providers = [
            {
              name = "fana";
              type = "file";
              disableDeletion = false;
              editable = false;
              updateIntervalSeconds = 30;
              options = {
                path = dashboardDirectory;
                foldersFromFilesStructure = true;
              };
            }
          ];
        };
        alerting.rules.settings = {
          apiVersion = 1;
          deleteRules =
            map
              (uid: {
                inherit uid;
                orgId = 1;
              })
              [
                "dns_upstream_failures"
                "dns_probe_down"
                "ups_exporter_down"
                "ups_on_battery"
                "ups_low_battery"
                "internal_pki_cert_missing"
                "internal_pki_cert_expiry_warning"
                "internal_pki_cert_expiry_critical"
                "public_tls_cert_expiry_warning"
                "public_tls_cert_expiry_critical"
                "pki_rotation_controller_failed"
                "pki_rotation_controller_stale"
                "thermal_cpu_hot"
                "thermal_storage_hot"
                "thermal_hba_export_failed"
                "thermal_hdd_hot"
                "darwin_ismc_export_failed"
              ];
          groups = [ ];
        };
      };
    };

    host.web.services.grafana = {
      upstream = "http://127.0.0.1:${toString cfg.port}";
    };

    systemd.services.grafana = {
      wants = [ "sops-install-secrets.service" ];
      after = [ "sops-install-secrets.service" ];
    };
  };
}
