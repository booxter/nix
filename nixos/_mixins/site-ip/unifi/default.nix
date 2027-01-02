{
  config,
  fleetInventory,
  fleetWebServices,
  lib,
  pkgs,
  ...
}:
let
  unifiPkgs = import ./pkgs pkgs;
  serviceAccount = "unifi-sync";
  controller = config.host.site.lan.ipController;
  siteNetwork = import ../../../../common/_lib/site-network.nix { inherit config; };
  policy = import ../../../../inventory/firewall.nix {
    inherit (config.host) site;
    inherit (fleetInventory) atticServers;
  };
  wireguardStaticRoutes = lib.mapAttrsToList (name: network: {
    destination = network.cidr;
    nextHopHost = network.server.host;
    distance = 1;
    name = "wg-${name}";
  }) config.host.wireguard.networks;
  environment = import ./environment.nix {
    firewall = policy // {
      networks = lib.mapAttrsToList (
        name: rules:
        let
          network = config.host.site.networks.${name};
        in
        rules
        // {
          inherit (network) cidr vlan;
          gateway = network.gateway.address;
          domain = config.host.network.lanDomain;
          pool = network.dhcp.range;
        }
      ) policy.networks;
    };
    dnsRecords = import ../../../_lib/fleet-web-dns-records.nix {
      fleetServices = fleetWebServices;
      inherit (siteNetwork) addressFor;
      lanDomain = config.host.network.lanDomain;
    };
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
      description = "Sync UniFi networks, firewall policies, reservations, DHCP, DNS and routes";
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
      description = "Periodically sync UniFi site configuration";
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
