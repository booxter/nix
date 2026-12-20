{
  config,
  lib,
  pkgs,
  ...
}:
let
  model = import ./model.nix { inherit config lib; };
  inherit (model) cfg;
  app = model.ssoApplication;
  accessGroups = if app == null then [ ] else builtins.attrValues app.roles;
  groupScopes = lib.genAttrs accessGroups (_: model.oidcScopes ++ [ "shelfmark_groups" ]);
  groupClaims = lib.genAttrs accessGroups (group: [ group ]);
  torrentSettings = lib.optionalAttrs (model.torrent != null) {
    PROWLARR_TORRENT_CLIENT = model.torrent.client.implementation;
    TRANSMISSION_URL = model.torrent.client.endpoint;
    TRANSMISSION_CATEGORY = model.torrent.label;
    TRANSMISSION_DOWNLOAD_DIR = model.torrent.path;
  };
  usenetSettings = lib.optionalAttrs (model.usenet != null) {
    PROWLARR_USENET_CLIENT = model.usenet.client.implementation;
    SABNZBD_URL = model.usenet.client.endpoint;
    SABNZBD_CATEGORY = model.usenet.category;
  };
  converterPackage = import ./ebook-converter { inherit pkgs; };
  sabnzbdSecret = if model.usenet == null then null else model.usenet.client.authentication.secret;
  writablePaths = lib.unique (
    [
      cfg.stateDir
      model.ebooks.path
      model.converter.stateDir
    ]
    ++ lib.optional (model.audiobooks != null) model.audiobooks.path
    ++ lib.optional (model.torrent != null) model.torrent.path
    ++ lib.optional (model.usenet != null) model.usenet.path
  );
  storageClaims = lib.unique (
    map (item: item.storage.claim) (
      builtins.filter (item: item != null) [
        model.ebooks
        model.audiobooks
        model.torrent
        model.usenet
      ]
    )
  );
in
{
  config = lib.mkIf (cfg != null) {
    services.shelfmark = {
      enable = true;
      package = pkgs.shelfmark;
      environment = {
        AUTH_METHOD = "oidc";
        CONFIG_DIR = cfg.stateDir;
        DISABLE_LOCAL_AUTH = "true";
        FLASK_HOST = "127.0.0.1";
        FLASK_PORT = model.port;
        HIDE_LOCAL_AUTH = "true";
        OIDC_ADMIN_GROUP = model.ssoApplication.roles.admin;
        OIDC_AUTO_PROVISION = "true";
        OIDC_BUTTON_LABEL = "SSO";
        OIDC_CLIENT_ID = model.oidcClient.clientId;
        OIDC_DISCOVERY_URL = model.oidcClient.discoveryUrl;
        OIDC_GROUP_CLAIM = "shelfmark_groups";
        OIDC_SCOPES = lib.concatStringsSep "," (model.oidcScopes ++ [ "shelfmark_groups" ]);
        OIDC_USE_ADMIN_GROUP = "true";
        RELEASE_VERSION = config.services.shelfmark.package.version;
        SESSION_COOKIE_SECURE = "true";
        EBOOK_CONVERTER_LIBRARY_ROOT = model.ebooks.path;
        EBOOK_CONVERTER_STATE_DIR = model.converter.stateDir;
      };
      declarative = {
        enable = true;
        apiKeyFile = config.sops.secrets."shelfmark/api_key".path;
        settings = {
          downloads = {
            DESTINATION = model.ebooks.path;
          }
          // lib.optionalAttrs (model.audiobooks != null) {
            DESTINATION_AUDIOBOOK = model.audiobooks.path;
          };
          general = lib.optionalAttrs (model.audiobookshelfService != null) {
            AUDIOBOOK_LIBRARY_URL = model.audiobookshelfService.public.url;
          };
          prowlarr_clients = torrentSettings // usenetSettings;
          advanced = {
            CUSTOM_SCRIPT = "${converterPackage}/bin/shelfmark-ebook-converter-hook";
            CUSTOM_SCRIPT_JSON_PAYLOAD = true;
            CUSTOM_SCRIPT_PATH_MODE = "absolute";
          };
        };
      };
    };

    users.users.${model.user} = {
      inherit (model) group;
      home = "/var/empty";
      isSystemUser = true;
    };

    systemd.tmpfiles.rules = [
      "d '${cfg.stateDir}' 0700 ${model.user} root - -"
    ];

    host.storage.claims = lib.mkMerge (
      map (claim: {
        ${claim}.attachments.shelfmark = { };
      }) storageClaims
    );

    host.backups.sources.shelfmark = {
      title = "Shelfmark";
      paths = [ "${cfg.stateDir}/plugins" ];
      database = {
        type = "sqlite";
        path = "${cfg.stateDir}/users.db";
        stagingDir = "${cfg.stateDir}-backup/latest";
        extraCopies = [
          {
            source = "${cfg.stateDir}/.flask_secret";
            mode = "0600";
            optional = false;
          }
          {
            source = "${cfg.stateDir}/settings.json";
            optional = false;
          }
        ];
      };
    };

    host.web.services.shelfmark = {
      upstream = "http://127.0.0.1:${toString model.port}";
      internal = {
        recommendedProxySettings = false;
        locationExtraConfig = ''
          proxy_set_header Host ${cfg.publicHostName};
          proxy_set_header X-Real-IP $remote_addr;
          proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
          proxy_set_header X-Forwarded-Proto $scheme;
          proxy_set_header X-Forwarded-Host ${cfg.publicHostName};
          proxy_set_header X-Forwarded-Server $hostname;
        '';
      };
      auth = {
        oidcRegistration = {
          displayName = "Shelfmark";
          originUrls = [ "${model.shelfmarkService.public.url}/api/auth/oidc/callback" ];
          originLanding = "${model.shelfmarkService.public.url}/";
          scopeMaps = groupScopes;
          claimMaps.shelfmark_groups.valuesByGroup = groupClaims;
          secret = {
            sopsKey = "shelfmark/oidc/client_secret";
            name = "shelfmark/oidc/client_secret";
            restartUnits = [ "shelfmark.service" ];
          };
        };
      };
    };

    sops.secrets."shelfmark/api_key" = {
      owner = model.user;
      inherit (model) group;
      restartUnits = [
        "shelfmark.service"
        "shelfmark-config.service"
      ];
    };
    sops.templates."shelfmark.env" = {
      owner = model.user;
      inherit (model) group;
      mode = "0400";
      content = ''
        OIDC_CLIENT_SECRET=${model.oidcClient.secret.placeholder}
        SHELFMARK_API_KEY=${config.sops.placeholder."shelfmark/api_key"}
      ''
      + lib.optionalString (sabnzbdSecret != null) ''
        SABNZBD_API_KEY=${builtins.getAttr sabnzbdSecret config.sops.placeholder}
      '';
      restartUnits = [ "shelfmark.service" ];
    };

    systemd.services.shelfmark = {
      wants = [ "sops-install-secrets.service" ];
      after = [ "sops-install-secrets.service" ];
      serviceConfig = {
        EnvironmentFile = config.sops.templates."shelfmark.env".path;
        Group = model.group;
        ReadWritePaths = writablePaths;
        StateDirectory = lib.mkForce "";
        UMask = lib.mkForce "0002";
        User = model.user;
      };
    };
  };
}
