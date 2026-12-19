{
  lib,
  pinepodsModel,
  pkgs,
  ...
}:
let
  inherit (pinepodsModel)
    cfg
    package
    apiUrl
    ollamaTunnelPort
    ;
  settings = pkgs.writeText "pinepods-settings.json" (
    builtins.toJSON (
      cfg.settings
      // {
        ai = cfg.settings.ai // {
          llm_backend = "remote";
          llm_model = cfg.adDetectionModel;
          llm_url = "http://127.0.0.1:${toString ollamaTunnelPort}/v1";
        };
      }
    )
  );
  service = executable: args: {
    requires = [ "pinepods-bootstrap-admin.service" ];
    after = [ "pinepods-bootstrap-admin.service" ];
    serviceConfig = {
      Type = "oneshot";
      ExecStart = lib.escapeShellArgs (
        [
          (lib.getExe' package executable)
          "--url"
          apiUrl
          "--api-key-file"
          "%d/api-key"
        ]
        ++ args
      );
      LoadCredential = "api-key:${pinepodsModel.apiKeyFile}";
      DynamicUser = true;
      TimeoutStartSec = "10min";
      UMask = "0077";
      NoNewPrivileges = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectHome = true;
      ProtectSystem = "strict";
      RestrictAddressFamilies = [ "AF_INET" ];
      IPAddressAllow = [ "localhost" ];
      IPAddressDeny = "any";
    };
  };
in
{
  config = lib.mkIf (cfg != null) {
    systemd.services.pinepods-config = lib.mkMerge [
      (service "pinepods-config" [
        "--settings-file"
        settings
      ])
      {
        description = "Reconcile PinePods server settings";
        wantedBy = [ "multi-user.target" ];
        partOf = [ "pinepods-bootstrap-admin.service" ];
        serviceConfig.RemainAfterExit = true;
      }
    ];
    systemd.services.pinepods-subscriptions = lib.mkMerge [
      (service "pinepods-enforce-subscriptions" [
        "--policy-file"
        (pkgs.writeText "pinepods-subscriptions.json" (builtins.toJSON cfg.subscriptions))
      ])
      {
        description = "Reconcile the PinePods owner's subscriptions";
        requires = [ "pinepods-config.service" ];
        after = [ "pinepods-config.service" ];
      }
    ];
    systemd.timers.pinepods-subscriptions = {
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnBootSec = "2min";
        OnCalendar = "*-*-* *:00/15:00";
      };
    };
  };
}
