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
}
