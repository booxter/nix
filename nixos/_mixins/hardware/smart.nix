{
  config,
  fleetInventory,
  lib,
  pkgs,
  ...
}:
let
  observabilityEnabled = config.host.observability.enable;
  exporterInternalPort = 19633;
  metricsEndpoint = fleetInventory.observability.endpoints.${config.networking.hostName}.smartctl;
  monitoredServices = [
    "smartd.service"
  ]
  ++ lib.optional observabilityEnabled "prometheus-smartctl-exporter.service";
in
{
  imports = [ ./smart-test.nix ];

  config = lib.mkIf (fleetInventory.disks ? ${config.networking.hostName}) {
    services.smartd = {
      enable = true;
      autodetect = true;
    };

    # Coldplug emits an event per disk. Group those events into one SMART
    # rescan so the daemons can finish starting even on a fully populated HBA.
    services.udev.extraRules = ''
      ACTION=="add|change|move|remove", SUBSYSTEM=="block", ENV{DEVTYPE}=="disk", KERNEL=="sd*|nvme*", RUN+="${config.systemd.package}/bin/systemctl --no-block start smart-rescan.timer"
    '';

    systemd.timers.smart-rescan.timerConfig = {
      OnActiveSec = "10s";
      AccuracySec = "1s";
      RemainAfterElapse = false;
    };
    systemd.services.smart-rescan = {
      description = "Rescan SMART devices after disk changes";
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${config.systemd.package}/bin/systemctl restart ${lib.concatStringsSep " " monitoredServices}";
      };
    };

    environment.systemPackages = [
      pkgs.hdparm
      pkgs.smartmontools
    ];

    services.prometheus.exporters.smartctl = lib.mkIf observabilityEnabled {
      enable = true;
      port = exporterInternalPort;
      listenAddress = "127.0.0.1";
      extraFlags = [
        "--smartctl.path=${pkgs.smartmontools}/bin/smartctl"
        # Discover replacements even before their serials enter inventory.
        "--smartctl.device-include=^(sd[a-z]+|nvme[0-9]+)$"
      ];
    };

    # Resolve the sd device group before service sandboxing is assembled.
    systemd.services.prometheus-smartctl-exporter = lib.mkIf observabilityEnabled {
      wants = [ "modprobe@sd_mod.service" ];
      after = [ "modprobe@sd_mod.service" ];
    };

    host.observability.prometheusEndpoints.smartctl = lib.mkIf observabilityEnabled {
      inherit (metricsEndpoint) port;
      upstream = "http://127.0.0.1:${toString exporterInternalPort}/metrics";
      scrape = {
        inherit (metricsEndpoint) component jobName profile;
      };
    };
  };
}
