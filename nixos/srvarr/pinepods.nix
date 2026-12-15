{ ... }:
{
  host.pinepods = {
    ollamaHost = "frame";
    adDetectionModel = "gemma3:27b";
    settings = {
      downloadsEnabled = true;
      selfServiceEnabled = false;
      podping.enabled = false;
      ytDlp = {
        auto_update = false;
        channel = "stable";
      };
      downloadMetadata = {
        folder_cover = false;
        episode_cover = false;
        metadata_sidecar = false;
        metadata_format = "both";
        metadata_subfolder = true;
      };
    };
    subscriptions = {
      autoDownload = true;
      autoTranscribe = true;
      autoAdDetect = true;
      adSkipAutoActivate = false;
    };
  };

  # TODO: Migrate this existing cluster to PostgreSQL's NixOS-managed default
  # under /var/lib/postgresql, then remove this override and both tmpfiles
  # rules. They exist only to preserve the legacy on-disk location safely.
  services.postgresql.dataDir = "/data/.state/nixarr/pinepods/postgresql";
  systemd.tmpfiles.rules = [
    "d /data/.state/nixarr/pinepods 0711 root root - -"
    "d /data/.state/nixarr/pinepods/postgresql 0700 postgres postgres - -"
  ];
}
