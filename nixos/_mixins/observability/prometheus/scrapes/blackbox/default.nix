{
  config,
  fleetInventory,
  fleetWebServices,
  lib,
  observabilityCatalog,
  blackboxHttpMtlsTlsConfig,
  prometheusMtlsTlsConfig,
}:
let
  networkTargets = import ./network-targets.nix { inherit config; };
  inherit (networkTargets)
    dnsProbeTargets
    publicDnsProbeTargets
    wanDnsProbeTargets
    wanHttpProbeTargets
    wanIcmpProbeTargets
    wanTcpProbeTargets
    ;
  localHost = config.networking.hostName;
  ingress = fleetInventory.webIngress.${config.host.realm} or null;
  publicWanHost = if ingress == null then "" else ingress.dynamicDns.hostname;
  publicServiceCatalog = map (contribution: {
    inherit (contribution) id;
    title = contribution.value.displayName;
    publicHost = contribution.value.public.hostName;
    probePath = contribution.value.health.frontend.path;
    availability = contribution.value.observability.availability;
  }) fleetWebServices.public;
  publicWanProbeUrlFor = service: "https://${publicWanHost}${service.probePath}";
  publicDnsModuleNameFor = service: "dns_public_${service.id}";
  publicDnsCnameRegexpFor =
    service:
    "^${lib.escapeRegex "${service.publicHost}."}\\s+[0-9]+\\s+IN\\s+CNAME\\s+${lib.escapeRegex "${publicWanHost}."}$";
  blackboxModuleFor =
    service: configuredModule:
    if configuredModule == "http_service" && service.internal.clientAuth == "mtls" then
      "http_service_mtls"
    else
      configuredModule;
  frontendProbeCatalog = map (
    contribution:
    let
      service = contribution.value;
      usePublic = service.public != null;
      baseUrl = if usePublic then service.public.url else service.internal.url;
    in
    {
      inherit (contribution) id;
      title = service.displayName;
      blackboxModule =
        if usePublic then
          service.health.frontend.module
        else
          blackboxModuleFor service service.health.frontend.module;
      probeUrl = "${baseUrl}${service.health.frontend.path}";
      scope = if usePublic then "external" else "internal";
      availability = service.observability.availability;
      url = "${baseUrl}/";
    }
  ) fleetWebServices.frontendProbes;
  backendProbeCatalog = map (
    contribution:
    let
      service = contribution.value;
    in
    {
      inherit (contribution) id;
      title = service.displayName;
      blackboxModule = blackboxModuleFor service service.health.backend.module;
      backend_probe = "http";
      backend_probe_title = service.health.backend.title;
      probeUrl = "https://${service.internal.serverName}:9443${service.health.backend.path}";
      scope = "backend";
      availability = service.observability.availability;
      url = "${service.internal.url}/";
    }
  ) fleetWebServices.backendProbes;
  serviceHttpProbeCatalog = frontendProbeCatalog ++ backendProbeCatalog;
  usesHttpMtls = builtins.any (service: (service.blackboxModule or null) == "http_service_mtls") (
    serviceHttpProbeCatalog
  );
  manualTlsServiceCatalog = [
    {
      id = "unifi";
      scope = "internal";
      title = "UniFi Console";
      probeUrl = "https://unifi.${config.host.network.lanDomain}/";
      url = "https://unifi.${config.host.network.lanDomain}/";
      tlsRotation = "manual";
    }
  ];
  serviceCatalog =
    frontendProbeCatalog
    ++ [
      {
        id = "proxmox";
        scope = "internal";
        title = "Proxmox VE";
        probeUrl = "https://proxmox.${config.host.network.lanDomain}/";
        url = "https://proxmox.${config.host.network.lanDomain}/";
      }
    ]
    ++ manualTlsServiceCatalog;
  publicDnsBlackboxModules = builtins.listToAttrs (
    map (service: {
      name = publicDnsModuleNameFor service;
      value = {
        dns = {
          preferred_ip_protocol = "ip4";
          query_name = service.publicHost;
          query_type = "CNAME";
          transport_protocol = "udp";
          valid_rcodes = [ "NOERROR" ];
          validate_answer_rrs.fail_if_none_matches_regexp = [ (publicDnsCnameRegexpFor service) ];
        };
        prober = "dns";
        timeout = "5s";
      };
    }) publicServiceCatalog
  );
  httpServiceModule = config.host.observability.blackbox.baseModules.http_service;
  blackboxModules =
    publicDnsBlackboxModules
    // lib.optionalAttrs usesHttpMtls {
      http_service_mtls = httpServiceModule // {
        http = httpServiceModule.http // {
          tls_config = blackboxHttpMtlsTlsConfig;
        };
      };
    };
  remoteBlackboxProbeSourceConfigs = map (source: removeAttrs source [ "host" ]) (
    builtins.filter (source: source.host != localHost) observabilityCatalog.blackboxSources
  );
  blackboxProbeSourceConfigs = [
    {
      exporter = "127.0.0.1:${toString config.services.prometheus.exporters.blackbox.port}";
      scheme = "http";
      path = "/probe";
      source = config.services.avahi.settings.server.host-name;
      networkScope = "lan";
      dnsResolver = null;
      httpOnly = false;
    }
  ]
  ++ remoteBlackboxProbeSourceConfigs;
  networkProbesFor =
    source: probes:
    let
      isVpnSource = source.networkScope == "vpn";
    in
    if source.httpOnly && probes != "http" then
      [ ]
    else if probes == "icmp" then
      if isVpnSource then
        builtins.filter (probe: probe.probe != "gateway") wanIcmpProbeTargets
      else
        wanIcmpProbeTargets
    else if probes == "tcp" then
      if isVpnSource then
        builtins.filter (probe: probe.probe != "gateway-dns") wanTcpProbeTargets
      else
        wanTcpProbeTargets
    else if probes == "dns" && source.dnsResolver != null then
      [
        {
          probe = "vpn-dns";
          probe_protocol = "dns";
          probe_title = "VPN DNS ${source.dnsResolver}:53";
          target = "${source.dnsResolver}:53";
        }
      ]
    else if probes == "dns" then
      wanDnsProbeTargets
    else
      wanHttpProbeTargets;
  mkBlackboxStaticConfigs =
    sources: probes:
    lib.concatMap (
      source:
      map (probe: {
        labels = {
          component = "blackbox";
          probe_family = "network";
          probe_role = "reachability";
          scrape_profile = "probe";
          network_scope = source.networkScope;
          prober_address = source.exporter;
          prober_scheme = source.scheme;
          prober_path = source.path;
          inherit (source) source;
          inherit (probe) probe probe_protocol probe_title;
        };
        targets = [ probe.target ];
      }) (networkProbesFor source probes)
    ) sources;
  publicDnsStaticConfigs = lib.concatMap (
    resolver:
    map (service: {
      labels = {
        component = "blackbox";
        probe_family = "dns";
        probe_protocol = "dns";
        probe_role = "public-service";
        scrape_profile = "probe";
        scope = "external";
        service = service.id;
        service_title = service.title;
        public_host = service.publicHost;
        module = publicDnsModuleNameFor service;
        inherit (resolver) resolver resolver_title;
      };
      targets = [ resolver.target ];
    }) publicServiceCatalog
  ) publicDnsProbeTargets;
  mkServiceHttpStaticConfig = service: {
    labels = {
      availability = service.availability or "always";
      component = "blackbox";
      module = service.blackboxModule or "http_service";
      probe_family = "service";
      probe_protocol = "http";
      probe_role = if service.scope == "backend" then "backend" else "frontdoor";
      probe_title = if service.scope == "backend" then "Backend" else "Front door";
      scrape_profile = "probe";
      scope = service.scope;
      service = service.id;
      service_title = service.title;
    }
    // lib.optionalAttrs (service ? tlsRotation) {
      tls_rotation = service.tlsRotation;
    }
    // lib.optionalAttrs (service ? backend_probe) {
      inherit (service) backend_probe backend_probe_title;
    };
    targets = [ service.probeUrl ];
  };
  serviceHttpRelabelConfigs = [
    {
      source_labels = [ "module" ];
      target_label = "__param_module";
    }
    {
      source_labels = [ "__address__" ];
      target_label = "__param_target";
    }
    {
      source_labels = [ "__param_target" ];
      target_label = "target";
    }
    {
      source_labels = [ "service" ];
      target_label = "instance";
    }
    {
      replacement = "127.0.0.1:${toString config.services.prometheus.exporters.blackbox.port}";
      target_label = "__address__";
    }
    {
      action = "labeldrop";
      regex = "module";
    }
  ];
  mkServiceHttpScrapeConfig = jobName: catalog: {
    job_name = jobName;
    metrics_path = "/probe";
    static_configs = map mkServiceHttpStaticConfig catalog;
    relabel_configs = serviceHttpRelabelConfigs;
  };
  blackboxProbeRelabelConfigs = [
    {
      source_labels = [ "__address__" ];
      target_label = "__param_target";
    }
    {
      source_labels = [ "__param_target" ];
      target_label = "target";
    }
    {
      separator = ":";
      source_labels = [
        "source"
        "probe"
      ];
      target_label = "instance";
    }
    {
      source_labels = [ "prober_address" ];
      target_label = "__address__";
    }
    {
      source_labels = [ "prober_scheme" ];
      target_label = "__scheme__";
    }
    {
      source_labels = [ "prober_path" ];
      target_label = "__metrics_path__";
    }
    {
      action = "labeldrop";
      regex = "prober_address|prober_scheme|prober_path";
    }
  ];
in
{
  inherit usesHttpMtls;
  modules = blackboxModules;

  assertions = lib.optional (publicServiceCatalog != [ ]) {
    assertion = ingress != null;
    message = "Public WAN probes require a dynamic-DNS web ingress in the Prometheus realm.";
  };

  scrapeConfigs = [
    (mkServiceHttpScrapeConfig "blackbox-services" serviceCatalog)
    (mkServiceHttpScrapeConfig "blackbox-backend" backendProbeCatalog)
    {
      job_name = "blackbox-public-wan";
      metrics_path = "/probe";
      params.module = [ "http_service" ];
      static_configs = map (service: {
        labels = {
          availability = service.availability or "always";
          component = "blackbox";
          probe_family = "service";
          probe_protocol = "http";
          probe_role = "public-wan";
          probe_title = "Public WAN";
          scrape_profile = "probe";
          scope = "external";
          service = service.id;
          service_title = service.title;
          public_host = service.publicHost;
        };
        targets = [ (publicWanProbeUrlFor service) ];
      }) publicServiceCatalog;
      relabel_configs = [
        {
          source_labels = [ "__address__" ];
          target_label = "__param_target";
        }
        {
          source_labels = [ "public_host" ];
          target_label = "__param_hostname";
        }
        {
          source_labels = [ "__param_target" ];
          target_label = "target";
        }
        {
          source_labels = [ "service" ];
          target_label = "instance";
        }
        {
          replacement = "127.0.0.1:${toString config.services.prometheus.exporters.blackbox.port}";
          target_label = "__address__";
        }
      ];
    }
    {
      job_name = "blackbox-dns";
      metrics_path = "/probe";
      params.module = [ "dns_udp" ];
      static_configs = map (resolver: {
        labels = {
          component = "blackbox";
          probe_family = "dns";
          probe_protocol = "dns";
          probe_role = "resolver";
          scrape_profile = "probe";
          resolver = resolver.resolver;
          resolver_title = resolver.resolver_title;
        };
        targets = [ resolver.target ];
      }) dnsProbeTargets;
      relabel_configs = [
        {
          source_labels = [ "__address__" ];
          target_label = "__param_target";
        }
        {
          source_labels = [ "__param_target" ];
          target_label = "target";
        }
        {
          source_labels = [ "resolver" ];
          target_label = "instance";
        }
        {
          replacement = "127.0.0.1:${toString config.services.prometheus.exporters.blackbox.port}";
          target_label = "__address__";
        }
      ];
    }
    {
      job_name = "blackbox-public-dns";
      metrics_path = "/probe";
      static_configs = publicDnsStaticConfigs;
      relabel_configs = [
        {
          source_labels = [ "module" ];
          target_label = "__param_module";
        }
        {
          source_labels = [ "__address__" ];
          target_label = "__param_target";
        }
        {
          source_labels = [ "__param_target" ];
          target_label = "target";
        }
        {
          separator = ":";
          source_labels = [
            "service"
            "resolver"
          ];
          target_label = "instance";
        }
        {
          replacement = "127.0.0.1:${toString config.services.prometheus.exporters.blackbox.port}";
          target_label = "__address__";
        }
        {
          action = "labeldrop";
          regex = "module";
        }
      ];
    }
    {
      job_name = "blackbox-icmp";
      metrics_path = "/probe";
      params.module = [ "icmp_ipv4" ];
      scrape_interval = "5s";
      tls_config = prometheusMtlsTlsConfig;
      static_configs = mkBlackboxStaticConfigs blackboxProbeSourceConfigs "icmp";
      relabel_configs = blackboxProbeRelabelConfigs;
    }
    {
      job_name = "blackbox-tcp";
      metrics_path = "/probe";
      params.module = [ "tcp_connect_ipv4" ];
      scrape_interval = "5s";
      tls_config = prometheusMtlsTlsConfig;
      static_configs = mkBlackboxStaticConfigs blackboxProbeSourceConfigs "tcp";
      relabel_configs = blackboxProbeRelabelConfigs;
    }
    {
      job_name = "blackbox-network-dns";
      metrics_path = "/probe";
      params.module = [ "dns_udp" ];
      scrape_interval = "5s";
      tls_config = prometheusMtlsTlsConfig;
      static_configs = mkBlackboxStaticConfigs blackboxProbeSourceConfigs "dns";
      relabel_configs = blackboxProbeRelabelConfigs;
    }
    {
      job_name = "blackbox-http";
      metrics_path = "/probe";
      params.module = [ "http_service" ];
      scrape_interval = "30s";
      tls_config = prometheusMtlsTlsConfig;
      static_configs = mkBlackboxStaticConfigs blackboxProbeSourceConfigs "http";
      relabel_configs = blackboxProbeRelabelConfigs;
    }
  ];
}
