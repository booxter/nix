{
  config,
  lib,
  pkgs,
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
  emailFields = [
    "user"
    "pass"
    "fromAddress"
    "ereaderDevices"
  ];
  validLibraries = lib.filterAttrs (_: library: library.media != null) model.libraries;
in
{
  config = lib.mkIf (cfg != null) {
    services.audiobookshelf = {
      enable = true;
      package = pkgs.audiobookshelf;
      dataDir = cfg.stateDir;
      inherit (model) group port user;
      apinix = import ./apinix.nix {
        inherit lib oidc;
        libraries = validLibraries;
        readers = lib.attrNames (
          lib.filterAttrs (
            _: person: lib.intersectLists accessGroups person.groups != [ ]
          ) config.host.sso.users
        );
        passwordFile = config.sops.secrets."audiobookshelf/bootstrap/password".path;
        email = lib.genAttrs emailFields (field: config.sops.secrets."audiobookshelf/email/${field}".path);
      };
    };

    users.users.${model.user} = {
      inherit (model) group;
      home = lib.mkForce "/var/empty";
      isSystemUser = true;
    };

    systemd.tmpfiles.rules = [
      "d '${cfg.stateDir}' 0700 ${model.user} root - -"
      # TODO: Remove the one-time key import after srvarr has migrated.
      "d /var/lib/apinix-audiobookshelf-setup 0700 ${model.user} ${model.group} -"
      "C /var/lib/apinix-audiobookshelf-setup/api-key 0600 ${model.user} ${model.group} - /var/lib/audiobookshelf-reconcile/api-key"
    ];

    host.storage.claims = lib.mkMerge (
      map (claim: {
        ${claim}.attachments.audiobookshelf = { };
      }) claims
    );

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
            restartUnits = [ "apinix-audiobookshelf.service" ];
          };
        };
      };
    };

    sops.secrets =
      lib.genAttrs
        (
          [ "audiobookshelf/bootstrap/password" ] ++ map (field: "audiobookshelf/email/${field}") emailFields
        )
        (_: {
          mode = "0400";
          restartUnits = [ "apinix-audiobookshelf.service" ];
        });

    # Upstream assumes dataDir lives under /var/lib. An absolute
    # StateDirectory is ignored by systemd, so retain only settings that work
    # for arbitrary state paths.
    systemd.services.audiobookshelf.serviceConfig = {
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
  };
}
