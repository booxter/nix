{
  config,
  kanidmModel,
  lib,
  pkgs,
  ...
}:
{
  config = lib.mkIf kanidmModel.enabled {
    host.maintenance.jobs = {
      kanidm-backup = {
        window = "overnight";
        durationMinutes = 10;
      };
      backup.after = [ "kanidm-backup" ];
    };

    services.kanidm = {
      package = pkgs.kanidmWithSecretProvisioning_1_12;
      server = {
        enable = true;
        settings = {
          adminbindpath = "/run/kanidmd/kanidm.socket";
          bindaddress = "127.0.0.1:${toString kanidmModel.kanidmPort}";
          domain = kanidmModel.idPublicHost;
          origin = "https://${kanidmModel.idPublicHost}";
          online_backup = {
            schedule = config.host.maintenance.schedules.kanidm-backup.start.dailyCron;
            versions = 14;
          };
        };
      };
    };

    host.backups.sources.kanidm.paths = [ config.services.kanidm.server.settings.online_backup.path ];
  };
}
