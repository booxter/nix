{
  config,
  lib,
  ...
}:
let
  cfg = config.host.observability;
  pkiRootCaPath = config.host.pki.authority.rootCaCertificate;
  endpoints = cfg.prometheusEndpoints;
  inherit (import ../../../inventory/telemetry.nix) scraper additionalReaders;
  readerMap =
    name: endpoint:
    let
      readers = [ scraper ] ++ additionalReaders.${name} or [ ];
    in
    ''
      map $ssl_client_s_dn $metrics_reader_${toString endpoint.port} {
        default 0;
        ${lib.concatMapStringsSep "\n" (reader: ''"CN=${reader}" 1;'') readers}
      }
    '';
  endpointSecretAttrName = endpointName: "prometheus-mtls-${endpointName}";
  endpointPortValues = map (endpoint: endpoint.port) (builtins.attrValues endpoints);
in
{
  options.host.observability = {
    prometheusEndpoints = lib.mkOption {
      type =
        with lib.types;
        attrsOf (
          submodule (
            { name, ... }:
            {
              options = {
                listenAddress = lib.mkOption {
                  type = str;
                  default = "0.0.0.0";
                  description = "Address for the mTLS endpoint to bind.";
                };

                port = lib.mkOption {
                  type = port;
                  description = "LAN-visible port for the mTLS endpoint.";
                };

                path = lib.mkOption {
                  type = str;
                  default = "/metrics";
                  description = "HTTP path exposed by the mTLS endpoint.";
                };

                upstream = lib.mkOption {
                  type = str;
                  description = "Upstream URL that nginx proxies to after mTLS auth.";
                };

                scraperAddress = lib.mkOption {
                  type = nullOr (addCheck str (import ../../../common/_lib/ipv4.nix { inherit lib; }).validIpv4);
                  default = null;
                  description = "Restrict access to the fleet scraper identity and its source IPv4 address.";
                };

                openFirewall = lib.mkOption {
                  type = bool;
                  default = true;
                  description = "Whether to open the firewall for the mTLS endpoint.";
                };

                serverName = lib.mkOption {
                  type = str;
                  default = config.networking.hostName;
                  description = "Server name presented by the nginx vhost for this endpoint.";
                };

                secretPrefix = lib.mkOption {
                  type = str;
                  default = "prometheus/${name}";
                  description = "Secret prefix containing server_crt_unencrypted and server_key for this endpoint.";
                };

                scrape = lib.mkOption {
                  type = nullOr (submodule {
                    options = {
                      jobName = lib.mkOption {
                        type = str;
                        default = name;
                        description = "Prometheus scrape job name.";
                      };

                      profile = lib.mkOption {
                        type = str;
                        default = "infrastructure";
                        description = "Semantic scrape policy consumed by alerts and dashboards.";
                      };

                      component = lib.mkOption {
                        type = str;
                        default = name;
                        description = "Component producing the metrics.";
                      };

                      service = lib.mkOption {
                        type = nullOr str;
                        default = null;
                        description = "Fleet web service represented by the endpoint, when applicable.";
                      };

                      availability = lib.mkOption {
                        type = enum [
                          "always"
                          "intermittent"
                        ];
                        default = if config.host.hardware.isLaptop then "intermittent" else "always";
                        description = "Availability policy for this scrape target.";
                      };

                      interval = lib.mkOption {
                        type = nullOr str;
                        default = null;
                        description = "Optional Prometheus scrape interval.";
                      };

                      labels = lib.mkOption {
                        type = attrsOf str;
                        default = { };
                        description = "Additional static labels attached to this target.";
                      };

                      metricRelabelConfigs = lib.mkOption {
                        type = listOf attrs;
                        default = [ ];
                        description = "Metric relabeling rules supplied by the endpoint owner.";
                      };
                    };
                  });
                  default = null;
                  description = "Optional central Prometheus discovery policy for this endpoint.";
                };
              };
            }
          )
        );
      default = { };
      description = "Nginx-fronted mTLS endpoints for remote Prometheus scrapes.";
    };

  };

  config = lib.mkIf (cfg.enable && endpoints != { }) {
    host.pki.certificates = lib.mapAttrs' (
      name: endpoint:
      lib.nameValuePair "observability_endpoint_server/${name}" {
        commonName = "prometheus-${name}.${config.networking.hostName}";
        inherit (endpoint) port secretPrefix;
        sans = config.host.network.certificateDnsNames;
      }
    ) endpoints;

    assertions = [
      {
        assertion =
          (builtins.length endpointPortValues) == (builtins.length (lib.unique endpointPortValues));
        message = "host.observability.prometheusEndpoints must not reuse listen ports on the same host.";
      }
    ];

    sops.secrets =
      lib.mapAttrs' (
        endpointName: endpoint:
        lib.nameValuePair "${endpointSecretAttrName endpointName}-server-crt" {
          key = "${endpoint.secretPrefix}/server_crt_unencrypted";
          owner = config.services.nginx.user;
          group = config.services.nginx.group;
          mode = "0400";
          restartUnits = [ "nginx.service" ];
        }
      ) endpoints
      // lib.mapAttrs' (
        endpointName: endpoint:
        lib.nameValuePair "${endpointSecretAttrName endpointName}-server-key" {
          key = "${endpoint.secretPrefix}/server_key";
          owner = config.services.nginx.user;
          group = config.services.nginx.group;
          mode = "0400";
          restartUnits = [ "nginx.service" ];
        }
      ) endpoints;

    services.nginx = {
      enable = true;
      recommendedProxySettings = true;
      recommendedTlsSettings = true;
      appendHttpConfig = lib.concatStringsSep "\n" (lib.mapAttrsToList readerMap endpoints);
      virtualHosts = lib.mapAttrs' (
        endpointName: endpoint:
        lib.nameValuePair "prometheus-mtls-${endpointName}" {
          inherit (endpoint) serverName;
          onlySSL = true;
          listen = [
            {
              addr = endpoint.listenAddress;
              inherit (endpoint) port;
              ssl = true;
            }
          ];
          sslCertificate = config.sops.secrets."${endpointSecretAttrName endpointName}-server-crt".path;
          sslCertificateKey = config.sops.secrets."${endpointSecretAttrName endpointName}-server-key".path;
          sslTrustedCertificate = pkiRootCaPath;
          extraConfig = ''
            ssl_client_certificate ${pkiRootCaPath};
            ssl_verify_client on;
            if ($metrics_reader_${toString endpoint.port} = 0) { return 403; }
          '';
          locations =
            if endpoint.scraperAddress == null then
              {
                ${endpoint.path}.proxyPass = endpoint.upstream;
              }
            else
              {
                "/".return = "404";
                "= ${endpoint.path}" = {
                  proxyPass = endpoint.upstream;
                  extraConfig = ''
                    allow ${endpoint.scraperAddress};
                    deny all;
                  '';
                };
              };
        }
      ) endpoints;
    };

    networking.firewall.allowedTCPPorts = lib.unique (
      builtins.concatMap (endpoint: lib.optional endpoint.openFirewall endpoint.port) (
        builtins.attrValues endpoints
      )
    );

    systemd.services.nginx = {
      wants = [ "sops-install-secrets.service" ];
      after = [ "sops-install-secrets.service" ];
    };
  };
}
