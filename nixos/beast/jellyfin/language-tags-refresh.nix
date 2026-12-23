{
  config,
  lib,
  pkgs,
  ...
}:
let
  name = "jellyfin-language-tags-refresh";
  timer = import ../../_mixins/maintenance/timer.nix pkgs;
  dependencies = [
    "jellyfin.service"
    "sops-install-secrets.service"
  ];
in
{
  host.maintenance.jobs.${name} = {
    window = "overnight";
    every.weeks = 2;
    resources.groups.jellyfin-language-tags = "exclusive";
    # Full scans took 90–101 minutes in November and December 2026.
    durationMinutes = 150;
  };
  host.maintenance.guardedUnits = [ "${name}.service" ];

  systemd = lib.mkMerge [
    (timer name config.host.maintenance.schedules.${name})
    {
      services.${name} = {
        description = "Force a full refresh of Jellyfin language tags";
        requires = dependencies;
        after = dependencies;
        restartIfChanged = false;
        stopIfChanged = false;
        serviceConfig = {
          Type = "oneshot";
          DynamicUser = true;
          LoadCredential = "api-key:${config.sops.secrets."jellyfin/apiKey".path}";
          TimeoutStartSec = "4h";
          ExecStart = lib.escapeShellArgs [
            (lib.getExe pkgs.curl)
            "--silent"
            "--show-error"
            "--fail"
            "--connect-timeout"
            "10"
            "--noproxy"
            "*"
            "--request"
            "POST"
            "--variable"
            "api_key@%d/api-key"
            "--expand-header"
            ''Authorization: MediaBrowser Token="{{api_key:trim}}"''
            "http://127.0.0.1:8096/LanguageTags/RefreshLanguageTags?type=everything"
          ];
        };
      };
    }
  ];
}
