{ config, lib, ... }:
{
  config = lib.mkIf config.services.kanidm.server.enable {
    host.maintenance.jobs = {
      kanidm-backup = {
        window = "overnight";
        durationMinutes = 10;
      };
      backup.after = [ "kanidm-backup" ];
    };

    services.kanidm.server.settings.online_backup = {
      schedule = config.host.maintenance.schedules.kanidm-backup.start.dailyCron;
      versions = 14;
    };

    host.backups.sources.kanidm.paths = [ config.services.kanidm.server.settings.online_backup.path ];
  };
}
