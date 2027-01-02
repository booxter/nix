{
  config,
  fleetWebServices,
  lib,
  pkgs,
  ...
}:
let
  unifiPkgs = import ./pkgs pkgs;
  serviceAccount = "unifi-sync";
  controller = config.host.site.lan.ipController;
  siteNetwork = import ../../../../common/_lib/site-network.nix {
    inherit config;
    pending = import ../../../../inventory/pending.nix;
  };
  webDnsRecords = import ../../../_lib/fleet-web-dns-records.nix {
    fleetServices = fleetWebServices;
    inherit (siteNetwork) addressFor;
    lanDomain = config.host.network.lanDomain;
  };
  wireguardStaticRoutes = lib.mapAttrsToList (name: network: {
    destination = network.cidr;
    nextHopHost = network.server.host;
    distance = 1;
    name = "wg-${name}";
  }) config.host.wireguard.networks;
  environment = import ./environment.nix {
    dnsRecords = webDnsRecords ++ siteNetwork.taggedDnsRecords;
    inherit (siteNetwork) addressFor reservations;
    baseUrl = controller.endpoint;
    lan = config.host.site.lan;
    lanDomain = config.host.network.lanDomain;
    inherit (controller) site;
    staticRoutes = wireguardStaticRoutes;
  };
  sync = import ./sync.nix {
    inherit pkgs environment;
    systemd = config.systemd.package;
    executable = lib.getExe unifiPkgs.unifi-sync;
  };
in
{
  imports = [ ./wireguard-dns-sync.nix ];

  config = lib.mkIf (config.host.network.ipController != null) {
    # Network changes are separate from routine reservation sync.
    environment.systemPackages = [ unifiPkgs.unifi-sync ];
    environment.etc."unifi-sync/isolation.json".source =
      let
        inherit (config.host.site.networks) agents;
        policy = import ../../../../common/_lib/agent-policy.nix { inherit (config.host) site; };
      in
      (pkgs.formats.json { }).generate "isolation.json" {
        inherit (policy)
          allowNew
          cidr
          dhcp
          gateway
          nonPublic
          vlan
          workstation
          ;
        inherit (controller) site;
        hostname = "zoltar";
        mac = agents.reservations.zoltar.macAddress;
        baseUrl = controller.endpoint;
        domain = config.host.network.lanDomain;
        pool = agents.dhcp.range;
      };

    security.sudo.extraRules = [
      {
        users = [ config.host.username ];
        runAs = serviceAccount;
        commands = [
          {
            command = "/run/current-system/sw/bin/unifi-isolation verify";
            options = [
              "NOPASSWD"
              "NOSETENV"
            ];
          }
        ];
      }
    ];

    host.observability.nodeExporter.textfile.periodicProducers.workstation-isolation =
      lib.mkIf (siteNetwork.reservations ? zoltar)
        {
          description = "Verify workstation network isolation";
          interval = "5min";
          addressFamilies = [
            "AF_INET"
            "AF_INET6"
            "AF_UNIX"
          ];
          command = [
            "${unifiPkgs.unifi-sync}/bin/unifi-isolation"
            "verify"
            "--metrics"
            config.host.observability.nodeExporter.textfile.periodicProducers.workstation-isolation.directory
          ];
        };

    users.users.${serviceAccount} = {
      isSystemUser = true;
      group = serviceAccount;
    };
    users.groups.${serviceAccount} = { };

    sops.secrets.unifiApiKey = {
      key = "unifi/api_key";
      owner = serviceAccount;
      group = serviceAccount;
      mode = "0400";
      restartUnits = [ "unifi-sync.service" ];
    };

    sops.templates."unifi-sync.env" = {
      owner = serviceAccount;
      group = serviceAccount;
      mode = "0400";
      content = ''
        UNIFI_API_KEY=${config.sops.placeholder.unifiApiKey}
      '';
      restartUnits = [ "unifi-sync.service" ];
    };

    system.activationScripts.unifiSyncApply = {
      deps = [ "etc" ];
      text = "${sync.activate}";
    };

    systemd.services.unifi-sync = {
      description = "Sync UniFi reservations, DHCP, DNS, and routes";
      wants = [
        "network-online.target"
        "sops-install-secrets.service"
      ];
      after = [
        "network-online.target"
        "sops-install-secrets.service"
      ];
      inherit environment;
      serviceConfig = sync.serviceConfig // {
        Type = "oneshot";
        User = serviceAccount;
        Group = serviceAccount;
        EnvironmentFile = config.sops.templates."unifi-sync.env".path;
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        ProtectControlGroups = true;
        ProtectKernelModules = true;
        ProtectKernelTunables = true;
        RestrictAddressFamilies = [
          "AF_UNIX"
          "AF_INET"
          "AF_INET6"
        ];
        RestrictSUIDSGID = true;
        SystemCallArchitectures = "native";
      };
    };

    systemd.timers.unifi-sync = {
      description = "Periodically sync UniFi reservations, DHCP, DNS, and routes";
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnBootSec = "10m";
        OnUnitActiveSec = "1h";
        RandomizedDelaySec = "10m";
        Persistent = true;
        Unit = "unifi-sync.service";
      };
    };
  };
}
