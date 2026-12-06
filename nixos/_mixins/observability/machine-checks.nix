{ config, lib, ... }:
let
  exporter = config.services.prometheus.exporters.node;
  traceInstance = "/sys/kernel/tracing/instances/node-exporter";
in
{
  config = lib.mkIf (config.host.observability.enable && config.host.proxmox.guest == null) {
    services.prometheus.exporters.node = {
      enabledCollectors = [ "perf" ];
      extraFlags = [
        "--collector.perf.tracepoint=mce:mce_record"
        "--collector.perf.disable-hardware-profilers"
        "--collector.perf.disable-software-profilers"
        "--collector.perf.disable-cache-profilers"
      ];
    };

    # perf-utils looks up the event ID on the first tracefs mount it sees.
    # Give the exporter its own read-only view while keeping global tracing private.
    systemd.tmpfiles.rules = [
      "d ${traceInstance} 0750 root ${exporter.group} -"
      "z ${traceInstance}/events/mce/mce_record/id 0440 root ${exporter.group} -"
    ];
    systemd.services.prometheus-node-exporter.serviceConfig = {
      InaccessiblePaths = [ "/sys/kernel/debug" ];
      BindReadOnlyPaths = [ "${traceInstance}:/sys/kernel/tracing" ];
      AmbientCapabilities = [ "CAP_PERFMON" ];
      CapabilityBoundingSet = [ "CAP_PERFMON" ];
    };
  };
}
