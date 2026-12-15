{
  pkgs,
  lib,
  utils,
  oidc,
  libraries,
  apiTokenFile,
  port,
}:
let
  reconcilePackage = pkgs.callPackage ./package { };
  settingsFile = pkgs.writeText "audiobookshelf-reconcile.json" (
    builtins.toJSON {
      oidc = {
        authActiveAuthMethods = [
          "local"
          "openid"
        ];
        authOpenIDIssuerURL = oidc.issuerUrl;
        authOpenIDAuthorizationURL = oidc.authorizationUrl;
        authOpenIDTokenURL = oidc.tokenUrl;
        authOpenIDUserInfoURL = oidc.userinfoUrl;
        authOpenIDJwksURL = oidc.jwksUrl;
        authOpenIDLogoutURL = null;
        authOpenIDClientID = oidc.clientId;
        authOpenIDClientSecret = null;
        authOpenIDTokenSigningAlgorithm = "ES256";
        authOpenIDButtonText = "SSO";
        # Local login remains available at /login?autoLaunch=0 for rollback.
        authOpenIDAutoLaunch = true;
        authOpenIDAutoRegister = true;
        authOpenIDMatchExistingBy = "username";
        authOpenIDMobileRedirectURIs = [ "audiobookshelf://oauth" ];
        authOpenIDGroupClaim = "abs_groups";
        authOpenIDAdvancedPermsClaim = "";
        authOpenIDSubfolderForRedirectURLs = "";
      };
      backups = {
        backupSchedule = "15 4 * * *";
        backupsToKeep = 2;
        maxBackupSize = 1;
      };
      libraries = lib.mapAttrsToList (_: library: {
        name = library.displayName;
        path = library.media.path;
        mediaType = "book";
        audiobooksOnly = library.media.contentType == "audiobooks";
        inherit (library) icon provider;
      }) libraries;
    }
  );
  reconcileCommand = utils.escapeSystemdExecArgs [
    (lib.getExe' reconcilePackage "audiobookshelf-reconcile")
    "--url"
    "http://127.0.0.1:${toString port}"
    "--api-token-credential"
    "api-token"
    "--client-secret-credential"
    "oidc-client-secret"
    "--settings-file"
    settingsFile
    "--restart-unit"
    "audiobookshelf.service"
  ];
in
{
  description = "Reconcile Audiobookshelf settings and libraries";
  wantedBy = [ "multi-user.target" ];
  wants = [
    "audiobookshelf.service"
    "sops-install-secrets.service"
  ];
  after = [
    "audiobookshelf.service"
    "sops-install-secrets.service"
  ];
  serviceConfig = {
    Type = "oneshot";
    LoadCredential = [
      "api-token:${apiTokenFile}"
      "oidc-client-secret:${oidc.secret.path}"
    ];
    ExecStart = reconcileCommand;
    CapabilityBoundingSet = "";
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
}
