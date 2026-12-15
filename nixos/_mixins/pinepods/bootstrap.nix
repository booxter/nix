{
  config,
  lib,
  pinepodsModel,
  utils,
  ...
}:
let
  inherit (pinepodsModel)
    bootstrapOwner
    bootstrapOwnerName
    cfg
    package
    port
    ;
  passwordSecret = "pinepods/bootstrap/password";
  keySecret = "pinepods/subscriptions/api_key";
  command = utils.escapeSystemdExecArgs [
    (lib.getExe' package "pinepods-bootstrap-admin")
    "--url"
    "http://127.0.0.1:${toString port}"
    "--username"
    bootstrapOwnerName
    "--full-name"
    bootstrapOwnerName
    "--email-file"
    config.sops.secrets.${bootstrapOwner.mailAddressSopsKey}.path
    "--password-file"
    config.sops.secrets.${passwordSecret}.path
    "--api-key-file"
    config.sops.secrets.${keySecret}.path
    "--generated-key-file"
    "/var/lib/pinepods-reconcile/api-key"
    "--active-key-file"
    pinepodsModel.apiKeyFile
  ];
in
{
  config = lib.mkIf (cfg != null && pinepodsModel.bootstrapReady) {
    sops.secrets = {
      ${keySecret} = {
        mode = "0400";
        restartUnits = [ "pinepods-bootstrap-admin.service" ];
      };
      ${passwordSecret} = {
        mode = "0400";
        restartUnits = [ "pinepods-bootstrap-admin.service" ];
      };
      ${bootstrapOwner.mailAddressSopsKey} = {
        mode = "0400";
        restartUnits = [ "pinepods-bootstrap-admin.service" ];
      };
    };

    systemd.services.pinepods-bootstrap-admin = {
      description = "Create the initial PinePods administrator";
      wantedBy = [ "multi-user.target" ];
      requires = [ "podman-pinepods.service" ];
      partOf = [ "podman-pinepods.service" ];
      wants = [ "sops-install-secrets.service" ];
      after = [
        "podman-pinepods.service"
        "sops-install-secrets.service"
      ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        RuntimeDirectory = "pinepods-reconcile";
        RuntimeDirectoryMode = "0700";
        StateDirectory = "pinepods-reconcile";
        StateDirectoryMode = "0700";
        UMask = "0077";
        TimeoutStartSec = "5min";
        ExecStart = command;
      };
    };
  };
}
