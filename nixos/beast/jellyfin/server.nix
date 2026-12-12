{ config, lib, ... }:
let
  gpu = config.host.hardware.gpu;
  qsvAvailable = gpu.vendor == "intel" && gpu.renderDevice != null;
in
{
  # Compose Cyrillic combining sequences before BGN's Cyrillic-only filter.
  systemd.services.jellyfin.environment.JELLYFIN_TRANSLITERATOR_ID =
    "NFC; Russian-Latin/BGN; Any-Latin; Latin-Ascii; Lower; NFD; [:Nonspacing Mark:] Remove; [:Punctuation:] Remove;";

  services.jellyfin.declarative.settings = {
    system = {
      ServerName = "main";
      LibraryScanFanoutConcurrency = 4;
      ParallelImageEncodingLimit = 2;
      EnableMetrics = true;
      InactiveSessionThreshold = 60;
      TrickplayOptions = {
        EnableHwAcceleration = qsvAvailable;
        EnableHwEncoding = qsvAvailable;
        ProcessThreads = 4;
      };
    };
    network.KnownProxies = [ "127.0.0.1" ];
    metadata.UseFileCreationTimeForDateAdded = false;
    encoding = {
      EnableHardwareEncoding = qsvAvailable;
      HardwareDecodingCodecs = [
        "h264"
        "hevc"
        "vp9"
        "av1"
      ];
      EnableDecodingColorDepth10Hevc = true;
      EnableDecodingColorDepth10Vp9 = true;
      AllowHevcEncoding = true;
      AllowAv1Encoding = false;
    }
    // lib.optionalAttrs qsvAvailable {
      HardwareAccelerationType = "qsv";
      QsvDevice = gpu.renderDevice;
    };
  };
}
