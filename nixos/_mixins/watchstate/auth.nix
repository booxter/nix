{
  config,
  lib,
  pkgs,
  utils,
  watchstateModel,
  ...
}:
let
  inherit (watchstateModel) cfg tools;
  systemUser = config.host.sso.applications.watchstate.bootstrapOwner;
  renderAuth = utils.escapeSystemdExecArgs [
    (lib.getExe' tools "watchstate-render-auth")
    "--system-user"
    systemUser
    "--password-file"
    config.sops.secrets."watchstate/system/password".path
    "--api-key-file"
    config.sops.secrets."watchstate/apiKey".path
    "--system-secret-file"
    config.sops.secrets."watchstate/systemSecret".path
    "--output"
    "/run/watchstate-auth/auth.env"
  ];
in
{
  config = lib.mkIf (cfg != null) {
    sops.secrets =
      lib.genAttrs
        [
          "watchstate/system/password"
          "watchstate/apiKey"
          "watchstate/systemSecret"
        ]
        (_: {
          owner = "root";
          group = "root";
          mode = "0400";
          restartUnits = [
            "watchstate-password-env.service"
            "podman-watchstate.service"
          ];
        });

    # WatchState loads its writable .env over the container environment.
    # Only touch that file as its owner while the container is stopped.
    systemd.services.podman-watchstate.serviceConfig.ExecStartPre = lib.mkAfter [
      (utils.escapeSystemdExecArgs [
        (lib.getExe' pkgs.util-linux "runuser")
        "-u"
        "watchstate"
        "--"
        (lib.getExe' tools "watchstate-clear-overrides")
        "${watchstateModel.dataDirectory}/config/.env"
      ])
    ];

    systemd.services.watchstate-password-env = {
      description = "Render the WatchState authentication environment";
      requires = [ "sops-install-secrets.service" ];
      after = [ "sops-install-secrets.service" ];
      before = [ "podman-watchstate.service" ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        RuntimeDirectory = "watchstate-auth";
        RuntimeDirectoryMode = "0700";
        UMask = "0077";
        ExecStart = renderAuth;
      };
    };
  };
}
