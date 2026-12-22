{
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  model = import ./model.nix { inherit config lib; };
  inherit (model) cfg;
  libraries = builtins.attrValues model.libraries;
  readablePaths = map (library: library.media.path) (
    builtins.filter (library: library.media != null && library.access == "readOnly") libraries
  );
  writablePaths = map (library: library.media.path) (
    builtins.filter (library: library.media != null && library.access == "readWrite") libraries
  );
  claims = lib.unique (
    map (library: library.media.storage.claim) (
      builtins.filter (library: library.media != null) libraries
    )
  );
  app = model.ssoApplication;
  accessGroups = if app == null then [ ] else builtins.attrValues app.roles;
  groupScopes = lib.genAttrs accessGroups (_: model.oidcScopes ++ [ "abs_groups" ]);
  groupClaims =
    lib.optionalAttrs (app != null && app.roles ? admin) {
      ${app.roles.admin} = [ "admin" ];
    }
    // lib.optionalAttrs (app != null && app.roles ? user) {
      ${app.roles.user} = [ "user" ];
    };
  oidc = model.oidcClient;
  validLibraries = lib.filterAttrs (_: library: library.media != null) model.libraries;
in
{
  config = lib.mkIf (cfg != null) {
    services.audiobookshelf = {
      enable = true;
      package = pkgs.audiobookshelf;
      dataDir = cfg.stateDir;
      inherit (model) group port user;
    };

    users.users.${model.user} = {
      inherit (model) group;
      home = lib.mkForce "/var/empty";
      isSystemUser = true;
    };

    systemd.tmpfiles.rules = [
      "d '${cfg.stateDir}' 0700 ${model.user} root - -"
    ];

    host.storage.claims = lib.mkMerge (
      map (claim: {
        ${claim}.attachments.audiobookshelf = { };
      }) claims
    );

    host.backups.sources.audiobookshelf = {
      title = "Audiobookshelf";
      paths = [
        "${cfg.stateDir}/metadata/backups"
        "/var/lib/audiobookshelf-reconcile"
      ];
    };

    services.nginx.commonHttpConfig = ''
      map $http_x_forwarded_host $audiobookshelf_proxy_host {
          default $http_x_forwarded_host;
          "" $host;
      }

      map $http_x_forwarded_proto $audiobookshelf_proxy_proto {
          default $http_x_forwarded_proto;
          "" $scheme;
      }
    '';

    host.web.services.audiobookshelf = {
      upstream = "http://127.0.0.1:${toString model.port}";
      internal = {
        recommendedProxySettings = false;
        locationExtraConfig = ''
          proxy_set_header Host $audiobookshelf_proxy_host;
          proxy_set_header X-Real-IP $remote_addr;
          proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
          proxy_set_header X-Forwarded-Proto $audiobookshelf_proxy_proto;
          proxy_set_header X-Forwarded-Host $audiobookshelf_proxy_host;
          proxy_set_header X-Forwarded-Server $hostname;
        '';
      };
      auth = {
        oidcRegistration = {
          displayName = "Audiobookshelf";
          originUrls = [
            "${model.service.public.url}/auth/openid/callback"
            "${model.service.public.url}/auth/openid/mobile-redirect"
          ];
          originLanding = "${model.service.public.url}/";
          scopeMaps = groupScopes;
          claimMaps.abs_groups.valuesByGroup = groupClaims;
          secret = {
            sopsKey = "audiobookshelf/oidc/client_secret";
            name = "audiobookshelf/oidc/client_secret";
            restartUnits = [ "audiobookshelf-reconcile.service" ];
          };
        };
      };
    };

    sops.secrets =
      lib.genAttrs
        [
          "audiobookshelf/bootstrap/api_token"
          "audiobookshelf/bootstrap/password"
          "audiobookshelf/mail"
        ]
        (_: {
          mode = "0400";
          restartUnits = [ "audiobookshelf-reconcile.service" ];
        });

    systemd.services = {
      # Upstream assumes dataDir lives under /var/lib. An absolute
      # StateDirectory is ignored by systemd, so retain only settings that work
      # for arbitrary state paths.
      audiobookshelf.serviceConfig = {
        StateDirectory = lib.mkForce null;
        WorkingDirectory = lib.mkForce cfg.stateDir;
        ReadOnlyPaths = readablePaths;
        ReadWritePaths = [ cfg.stateDir ] ++ writablePaths;
        LockPersonality = true;
        NoNewPrivileges = true;
        PrivateDevices = true;
        PrivateTmp = true;
        ProtectClock = true;
        ProtectControlGroups = true;
        ProtectHome = true;
        ProtectHostname = true;
        ProtectKernelLogs = true;
        ProtectKernelModules = true;
        ProtectKernelTunables = true;
        ProtectProc = "invisible";
        ProtectSystem = "strict";
        RemoveIPC = true;
        RestrictAddressFamilies = [
          "AF_UNIX"
          "AF_INET"
          "AF_INET6"
        ];
        RestrictNamespaces = true;
        RestrictRealtime = true;
        RestrictSUIDSGID = true;
        SystemCallArchitectures = "native";
      };

      audiobookshelf-reconcile = import ./reconcile-service.nix {
        inherit
          pkgs
          lib
          utils
          oidc
          ;
        inherit (model) port;
        inherit (cfg) settings;
        libraries = validLibraries;
        passwordFile = config.sops.secrets."audiobookshelf/bootstrap/password".path;
        apiTokenFile = config.sops.secrets."audiobookshelf/bootstrap/api_token".path;
        mailFile = config.sops.secrets."audiobookshelf/mail".path;
      };
    };
  };
}
