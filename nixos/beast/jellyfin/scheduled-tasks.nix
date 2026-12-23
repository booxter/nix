{ config, inputs, ... }:
{
  imports = [ inputs.apinix.nixosModules.default ];

  apinix.jellyfin = {
    enable = true;
    inherit (config.services.jellyfin.declarative) apiKeyFile;

    # Incremental refresh only. The fortnightly full refresh uses the plugin API.
    resources.scheduledTasks.LanguageTagsSetsRefreshLibraryTask.triggers = [
      {
        Type = "DailyTrigger";
        TimeOfDayTicks = 2 * 60 * 60 * 10000000;
      }
    ];
  };

  systemd.services.apinix-jellyfin.after = [
    "sops-install-secrets.service"
    "jellyfin-config.service"
  ];

  # A newly installed plugin only registers its tasks after Jellyfin restarts.
  systemd.timers.apinix-jellyfin = {
    wantedBy = [ "timers.target" ];
    timerConfig.OnUnitInactiveSec = "15min";
  };
}
