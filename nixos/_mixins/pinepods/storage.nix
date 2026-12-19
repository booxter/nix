{
  lib,
  pinepodsModel,
  storageIdentities,
  ...
}:
let
  inherit (pinepodsModel)
    cfg
    dataDir
    storageGroup
    user
    ;
in
{
  config = lib.mkIf (cfg != null) {
    users.users.${user} = lib.mkIf (storageGroup != null) {
      isSystemUser = true;
      group = storageGroup;
      home = "/var/empty";
      uid = storageIdentities.users.${user}.uid;
    };

    systemd.tmpfiles.rules = lib.optionals (storageGroup != null) [
      "d ${dataDir} 0700 ${user} ${storageGroup} - -"
      "d ${dataDir}/backups 0700 ${user} ${storageGroup} - -"
    ];

    host.backups.sources.pinepods = {
      title = "PinePods";
      database = {
        type = "sqlite";
        path = "${dataDir}/pinepods.db";
        stagingDir = "/var/lib/pinepods-backup/latest";
      };
    };

    host.storage.claims.media = {
      directories."podcasts/pinepods" = {
        owner = user;
        mode = "0750";
      };
      attachments.pinepods = { };
    };
  };
}
