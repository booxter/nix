{ config, lib, ... }:
let
  start = config.host.maintenance.schedules.jellyfin-language-tags-incremental.start;
  languageTags = (import ./plugin-registry.nix).plugins.language-tags;
in
{
  host.maintenance.jobs.jellyfin-language-tags-incremental = {
    window = "overnight";
    durationMinutes = 60;
    resources.groups.jellyfin-language-tags = "exclusive";
  };

  # Incremental refresh only. The fortnightly full refresh uses the plugin API.
  services.jellyfin.apinix.resources.scheduledTasks.LanguageTagsSetsRefreshLibraryTask = {
    providedByPlugin = lib.replaceStrings [ "-" ] [ "" ] languageTags.id;
    triggers = [
      {
        Type = "DailyTrigger";
        TimeOfDayTicks = start.seconds * 10000000;
      }
    ];
  };
}
