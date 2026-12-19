{
  config,
  lib,
  pkgs,
  watchstateModel,
  ...
}:
let
  inherit (watchstateModel)
    cfg
    dataDirectory
    jellyfin
    libraryPath
    localUrl
    server
    tools
    ;
  uid = 296;
  console = "${server}/bin/watchstate-console";
  redisDir = "${dataDirectory}/cache";
  application = {
    unitConfig.RequiresMountsFor = [
      dataDirectory
      libraryPath
    ];
    environment = {
      TZ = config.host.site.timeZone;
      WS_DATA_PATH = dataDirectory;
      WS_TRUST_LOCAL = "true";
      WS_CRON_IMPORT = "true";
      WS_CRON_IMPORT_AT = "0 */12 * * *";
      WS_CRON_EXPORT = "true";
      WS_CRON_EXPORT_AT = "30 */12 * * *";
      WS_CRON_MEDIA_HEALTH = "true";
      WS_CRON_MEDIA_HEALTH_AT = "0 5 * * *";
      WS_MEDIA_HEALTH_CHECK_FILES = "true";
      WS_CRON_BACKUP = "false";
      WS_HTTP_SYNC_REQUESTS = "true";
      WS_EVENTS_QUEUE_DRIVER = "redis";
      WS_CACHE_URL = "redis://127.0.0.1:6379";
      XDG_DATA_HOME = dataDirectory;
      XDG_CACHE_HOME = "/tmp";
    };
    serviceConfig = {
      User = "watchstate";
      Group = "watchstate";
      WorkingDirectory = dataDirectory;
      EnvironmentFile = "/run/watchstate-auth/auth.env";
      UMask = "0077";
      NoNewPrivileges = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectHome = true;
      ProtectSystem = "strict";
      ReadWritePaths = [ dataDirectory ];
      ReadOnlyPaths = [ libraryPath ];
      CapabilityBoundingSet = "";
    };
  };
  dependencies = [
    "redis-watchstate.service"
    "watchstate-password-env.service"
  ];
in
{
  config = lib.mkIf (cfg != null && jellyfin != null) {
    users.groups.watchstate.gid = uid;
    users.users.watchstate = {
      description = "WatchState service user";
      isSystemUser = true;
      group = "watchstate";
      inherit uid;
      home = dataDirectory;
      createHome = false;
    };

    systemd.tmpfiles.rules = [
      "d ${dataDirectory} 0700 watchstate watchstate - -"
      "d ${redisDir} 0700 watchstate watchstate - -"
    ];

    # WatchState persists the event stream alongside the application cache.
    services.redis.servers.watchstate = {
      enable = true;
      user = "watchstate";
      group = "watchstate";
      bind = "127.0.0.1";
      port = 6379;
      appendOnly = true;
      settings = {
        dir = lib.mkForce redisDir;
        dbfilename = lib.mkForce "redis.rdb";
      };
    };
    systemd.services.redis-watchstate.serviceConfig.ReadWritePaths = [ redisDir ];

    systemd.services.watchstate = lib.mkMerge [
      application
      {
        description = "WatchState media synchronization";
        wantedBy = [ "multi-user.target" ];
        requires = dependencies;
        wants = [
          "network-online.target"
          "watchstate-worker.service"
        ];
        after = dependencies ++ [ "network-online.target" ];
        serviceConfig = {
          # Finish migrations before either the web server or the worker can use the database.
          ExecStartPre = [
            "${tools}/bin/watchstate-clear-overrides ${dataDirectory}/config/.env"
            "${console} system:routes"
            "${console} events:cache"
            "${console} db:legacy --execute"
            "${lib.getExe' pkgs.coreutils "env"} CONTAINER_INIT=1 ${console} db:migrate --execute"
            "${console} db:maintenance"
            "${console} db:index"
            "${console} system:apikey -q"
          ];
          ExecStart = "${lib.getExe server} --listen ${lib.removePrefix "http://" localUrl}";
          ExecStartPost = "${lib.getExe pkgs.curl} -fsS --retry 60 --retry-all-errors --retry-delay 1 ${localUrl}/v1/api/system/healthcheck";
          TimeoutStartSec = "10min";
          Restart = "on-failure";
          RestartSec = 5;
        };
      }
    ];

    systemd.services.watchstate-worker = lib.mkMerge [
      application
      {
        description = "WatchState scheduler and event worker";
        requires = [ "watchstate.service" ];
        after = [ "watchstate.service" ];
        partOf = [ "watchstate.service" ];
        serviceConfig = {
          ExecStart = "${console} system:worker -v";
          Restart = "always";
          RestartSec = 1;
        };
      }
    ];

    systemd.services.watchstate-export = lib.mkMerge [
      application
      {
        description = "Export WatchState playback state";
        requires = [ "watchstate.service" ];
        after = [ "watchstate.service" ];
        serviceConfig = {
          Type = "oneshot";
          ExecStart = "${console} state:backup --keep --sync-requests --no-interaction -v";
          TimeoutStartSec = "2h";
        };
      }
    ];
  };
}
