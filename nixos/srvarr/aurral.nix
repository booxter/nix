{ config, ... }:
{
  host.aurral = {
    stateDir = "/data/.state/nixarr/aurral";
    storageClaim = "media";
    libraryRoots = [ "/data/media/library/music" ];
    publicHostName = "mu.${config.host.network.publicDomain}";
  };

  services.aurral.apinix = {
    settings.server = {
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
    resources.plugins.lidarr = {
      enabled = true;
      priority = 30;
    };
  };
}
