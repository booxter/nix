{
  config,
  inputs,
  lib,
  ...
}:
let
  start = config.host.maintenance.schedules.jellyfin-language-tags-incremental.start;
  clock = map lib.toIntBase10 (lib.splitString ":" start);
  minutes = builtins.head clock * 60 + lib.last clock;
in
{
  imports = [ inputs.apinix.nixosModules.default ];

  host.maintenance.jobs.jellyfin-language-tags-incremental = {
    window = "overnight";
    durationMinutes = 60;
    resources.groups.jellyfin-language-tags = "exclusive";
  };

  apinix.jellyfin = {
    enable = true;
    inherit (config.services.jellyfin.declarative) apiKeyFile;

    # Incremental refresh only. The fortnightly full refresh uses the plugin API.
    resources.scheduledTasks.LanguageTagsSetsRefreshLibraryTask.triggers = [
      {
        Type = "DailyTrigger";
        TimeOfDayTicks = minutes * 60 * 10000000;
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
