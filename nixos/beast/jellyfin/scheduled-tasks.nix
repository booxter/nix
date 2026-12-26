{
  config,
  apinixRuntimes,
  lib,
  pkgs,
  utils,
  ...
}:
let
  start = config.host.maintenance.schedules.jellyfin-language-tags-incremental.start;
  jellyfin = config.services.jellyfin;
  schedule = (pkgs.formats.json { }).generate "jellyfin-schedule.json" {
    # Incremental refresh only. The fortnightly full refresh uses the plugin API.
    resources.scheduledTasks.LanguageTagsSetsRefreshLibraryTask.triggers = [
      {
        Type = "DailyTrigger";
        TimeOfDayTicks = start.seconds * 10000000;
      }
    ];
  };
in
{
  host.maintenance.jobs.jellyfin-language-tags-incremental = {
    window = "overnight";
    durationMinutes = 60;
    resources.groups.jellyfin-language-tags = "exclusive";
  };

  # Apinix validates all tasks before installing plugins. Language Tags only
  # registers its task after Jellyfin restarts, so apply its schedule last.
  systemd.services.apinix-jellyfin.serviceConfig.ExecStartPost = lib.mkAfter [
    (
      utils.escapeSystemdExecArgs [
        (lib.getExe apinixRuntimes.jellyfin)
        "apply"
        "jellyfin"
        "--package-version"
        jellyfin.package.version
        "--url"
        jellyfin.apinix.url
        "--config"
        schedule
        "--state-dir"
        "/var/lib/apinix-jellyfin"
        "--api-key-file"
      ]
      + " %d/api-key"
    )
  ];
}
