{ config, ... }:
{
  host.aurral = {
    settings = {
      security.localNetworkBypass.enabled = false;
      integrations = {
        ytdlp = {
          enabled = true;
          priority = 50;
        };
        ticketmaster.searchRadiusMiles = 50;
      };
      qualityProfile = {
        cutoff = "flac-standard";
        automaticUpgrades = false;
        intervalDays = 2;
      };
    };
    plugins.lidarr = {
      enabled = true;
      priority = 30;
    };
    stateDir = "/data/.state/nixarr/aurral";
    storageClaim = "media";
    libraryRoots = [ "/data/media/library/music" ];
    publicHostName = "mu.${config.host.network.publicDomain}";
  };
}
