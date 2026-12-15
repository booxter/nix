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
  instances = builtins.filter (instance: instance.apiRegistration != null) (
    builtins.attrValues model.instances
  );
  credentialName = instance: "api-${instance.name}";
  desiredFor =
    instance:
    let
      api = instance.apiRegistration;
    in
    {
      key = instance.name;
      displayName = instance.displayName;
      interface = api.interface;
      enabled = instance.enable;
      inherit (api) url;
      credential.name = credentialName instance;
      inherit (instance) settings;
    };
  configuration = pkgs.writeText "houndarr-reconcile.json" (
    builtins.toJSON { instances = map desiredFor instances; }
  );
  apiUnits = lib.unique (
    builtins.filter (unit: unit != null) (map (instance: instance.apiRegistration.localUnit) instances)
  );
  loadCredentials = map (
    instance: "${credentialName instance}:${instance.apiRegistration.authentication.apiKey.source}"
  ) instances;
  command = utils.escapeSystemdExecArgs [
    (lib.getExe' cfg.toolsPackage "houndarr-reconcile")
    "--data-dir"
    cfg.stateDir
    "--config"
    configuration
  ];
in
{
  config = lib.mkIf cfg.enable {
    systemd.services.houndarr-reconcile = {
      description = "Reconcile declarative Houndarr instances";
      requires = [ "nginx.service" ] ++ apiUnits;
      after = [ "nginx.service" ] ++ apiUnits;
      before = [ "houndarr.service" ];
      environment.SSL_CERT_FILE = "/etc/ssl/certs/ca-bundle.crt";
      serviceConfig = {
        Type = "oneshot";
        ExecStart = command;
        Restart = "on-failure";
        RestartSec = "2s";
        User = cfg.user;
        Group = cfg.group;
        LoadCredential = loadCredentials;
        UMask = "0077";
        CapabilityBoundingSet = "";
        IPAddressAllow = [
          "localhost"
        ]
        ++ lib.unique (builtins.concatMap (instance: instance.apiRegistration.allowedCidrs) instances);
        IPAddressDeny = "any";
        NoNewPrivileges = true;
        PrivateDevices = true;
        PrivateTmp = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        ReadWritePaths = [ cfg.stateDir ];
        RestrictAddressFamilies = [
          "AF_INET"
          "AF_INET6"
          "AF_UNIX"
        ];
      };
      unitConfig.RequiresMountsFor = cfg.stateDir;
    };

    systemd.paths = lib.listToAttrs (
      map (instance: {
        name = "houndarr-${instance.name}-api-credential";
        value = {
          wantedBy = [ "paths.target" ];
          pathConfig = {
            PathChanged = instance.apiRegistration.authentication.apiKey.source;
            Unit = "houndarr-reconcile.service";
          };
        };
      }) instances
    );
  };
}
