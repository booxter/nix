{
  loki = {
    port = 10443;
    path = "/loki/api/v1/push";
  };
  tempo = {
    port = 11443;
    path = "/v1/traces";
    producers = [ "srvarr" ];
  };
  scraper = "prometheus-node-scraper";
  additionalReaders = {
    jellyfin = [
      "jellyfin-upload-policy.srvarr"
      "sketchybar-jellyfin.mair"
      "sketchybar-jellyfin.mmini"
    ];
    wg-home = [ "wg-home-dns-sync.pki" ];
  };
  tunnel = {
    port = 18443;
    path = "/metrics";
    jobName = "workstation-tunnel";
    profile = "application";
    component = "workstation-tunnel";
    metricRelabelConfigs = [
      {
        action = "keep";
        source_labels = [ "__name__" ];
        regex = "commands_(poll_.*|queue_.*|polled_total|enqueued_total)";
      }
      {
        action = "labelkeep";
        regex = "__name__|instance|job|realm|component|scrape_profile|availability|le|error_kind|drop_reason";
      }
    ];
  };
}
