{
  config,
  lib,
  pinepodsModel,
  pkgs,
  utils,
  ...
}:
let
  inherit (pinepodsModel)
    cfg
    dataDir
    downloadsDir
    server
    oidcClient
    apiUrl
    storageGroup
    user
    ;
  complete =
    pinepodsModel.bootstrapReady && downloadsDir != null && storageGroup != null && oidcClient != null;
  dependencies = [
    "network-online.target"
    "pinepods-ai.service"
    "stunnel.service"
    "sops-install-secrets.service"
  ];
  readinessCommand = utils.escapeSystemdExecArgs [
    (lib.getExe pkgs.curl)
    "--fail"
    "--silent"
    "--show-error"
    "--retry"
    "60"
    "--retry-all-errors"
    "--retry-delay"
    "2"
    "--retry-max-time"
    "300"
    "--connect-timeout"
    "2"
    "--max-time"
    "5"
    "${apiUrl}/api/health"
  ];
in
{
  config = lib.mkIf (cfg != null && complete) {
    sops.templates."pinepods.env" = {
      owner = "root";
      group = "root";
      mode = "0400";
      content = ''
        OIDC_CLIENT_SECRET=${oidcClient.secret.placeholder}
      '';
      restartUnits = [ "pinepods.service" ];
    };

    systemd.services.pinepods = {
      description = "PinePods podcast server";
      wantedBy = [ "multi-user.target" ];
      wants = dependencies;
      after = dependencies;
      environment = {
        DB_TYPE = "sqlite";
        VALKEY_MODE = "memory";
        HOSTNAME = pinepodsModel.service.public.url;
        PINEPODS_PORT = "443";
        PROXY_PROTOCOL = "https";
        REVERSE_PROXY = "False";
        SEARCH_API_URL = "https://search.pinepods.online/api/search";
        PEOPLE_API_URL = "https://people.pinepods.online";
        DEBUG_MODE = "false";
        DEFAULT_LANGUAGE = "en";
        TZ = config.host.site.timeZone;
        DB_PATH = "${dataDir}/pinepods.db";
        SERVER_URL = pinepodsModel.service.public.url;
        PINEPODS_WEB_ROOT = "${server.web}/html";
        PINEPODS_AI_URL = "http://127.0.0.1:8100";
        YTDLP_PATH = lib.getExe pkgs.yt-dlp;

        # Native and gPodder-compatible clients authenticate with a
        # username and password even though browsers normally use SSO.
        OIDC_DISABLE_STANDARD_LOGIN = "false";
        OIDC_PROVIDER_NAME = "SSO";
        OIDC_CLIENT_ID = oidcClient.clientId;
        OIDC_AUTHORIZATION_URL = oidcClient.authorizationUrl;
        OIDC_TOKEN_URL = oidcClient.tokenUrl;
        OIDC_USER_INFO_URL = oidcClient.userinfoUrl;
        OIDC_BUTTON_TEXT = "Login with SSO";
        OIDC_SCOPE = lib.concatStringsSep " " (pinepodsModel.oidcScopes ++ [ "pinepods_roles" ]);
        OIDC_BUTTON_COLOR = "#111827";
        OIDC_BUTTON_TEXT_COLOR = "#ffffff";
        OIDC_NAME_CLAIM = "name";
        OIDC_EMAIL_CLAIM = "email";
        OIDC_USERNAME_CLAIM = "preferred_username";
        OIDC_ROLES_CLAIM = "pinepods_roles";
        OIDC_USER_ROLE = "user";
        OIDC_ADMIN_ROLE = "admin";
      };
      serviceConfig = {
        User = user;
        Group = storageGroup;
        EnvironmentFile = config.sops.templates."pinepods.env".path;
        ExecStartPre = "${server.migrations}/bin/pinepods-db-setup";
        ExecStart = lib.getExe server;
        ExecStartPost = readinessCommand;
        TimeoutStartSec = "10min";
        Restart = "on-failure";
        RestartSec = 5;
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        ReadWritePaths = [ dataDir ];
        # Existing episode rows contain absolute paths under /opt/pinepods.
        BindPaths = [
          "${downloadsDir}:/opt/pinepods/downloads"
          "${dataDir}/backups:/opt/pinepods/backups"
        ];
      };
    };
  };
}
