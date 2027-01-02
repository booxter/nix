{
  disks,
  hosts,
  lib,
}:
let
  realms.home.prometheusServer = "fana";
  linux = lib.filterAttrs (_: host: host.platform == "nixos" && realms ? ${host.realm}) (
    removeAttrs hosts (import ./pending.nix)
  );
  smartctl = {
    port = 9633;
    path = "/metrics";
    jobName = "smartctl";
    profile = "hardware";
    component = "smartctl";
  };
  cgroup = {
    port = 13232;
    path = "/metrics";
    jobName = "cgroup";
    profile = "infrastructure";
    component = "cgroup";
    interval = "15s";
    metricRelabelConfigs = [
      # Keep service totals and VM scopes. Only Nix builds need child accounting.
      {
        action = "keep";
        source_labels = [ "cgroup" ];
        regex = lib.concatStringsSep "|" [
          ".*[.]slice/[^/]+[.]service"
          "qemu[.]slice/[^/]+[.]scope"
          "system[.]slice/nix-daemon[.]service/(nix-daemon|nix-build-(uid|pid)-[0-9]+(-[0-9]+)?)"
        ];
      }
      {
        action = "keep";
        source_labels = [ "__name__" ];
        regex = lib.concatStringsSep "|" [
          "cgroup_cpu_(usage|throttled)_seconds_total"
          "cgroup_pids_current"
          "cgroup_io_(read|write)_(bytes|operations)_total"
          "cgroup_(cpu|io|memory)_pressure_(waiting|stalled)_seconds_total"
          "cgroup_memory_events_oom_kill_total"
          "cgroup_memory_(current|peak|anon|active_anon|inactive_anon|swapcached|shmem|swap_current)_bytes"
        ];
      }
    ];
  };
in
{
  inherit realms;

  grafanaUids = {
    prometheus = "PBFA97CFB590B2093";
    alertmanager = "P3A7B7B4C0D9E6F1";
    loki = "P8E80F9AEF21F6940";
    tempo = "tempo";
  };

  # Scrape only CAKE textfile metrics at high resolution on these nodes.
  cakeSources = [ "srvarr" ];

  blackboxSources = {
    beast = { };
    frame = { };
    srvarr = {
      networkScope = "vpn";
      dnsResolver = "10.128.0.1";
      directHttpComparison = true;
    };
  };

  dashboardOverrides = {
    beast = {
      gpuVendor = "intel";
      backupServer = true;
    };
    frame.gpuVendor = "amd";
    mair.laptop = true;
  };

  endpoints =
    lib.recursiveUpdate
      (lib.mapAttrs (
        name: _: { inherit cgroup; } // lib.optionalAttrs (disks ? ${name}) { inherit smartctl; }
      ) linux)
      (
        {
          srvarr.alloy = {
            port = 12346;
            path = "/metrics";
            jobName = "alloy";
            profile = "infrastructure";
            component = "alloy";
          };
          beast.lolek = {
            port = 9568;
            path = "/metrics";
            jobName = "lolek";
            profile = "application";
            component = "lolek";
            service = "lolek";
          };
          gw.wg-home = {
            port = 9586;
            path = "/metrics";
            jobName = "wireguard";
            profile = "network";
            component = "wireguard";
            wireguardNetwork = "home";
          };
        }
        // lib.optionalAttrs (linux ? zoltar) {
          zoltar.workstation-tunnel = (import ./telemetry.nix).tunnel;
        }
      );
}
