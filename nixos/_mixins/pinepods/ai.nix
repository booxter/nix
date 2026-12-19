{
  config,
  lib,
  pinepodsModel,
  ...
}:
let
  inherit (pinepodsModel)
    aiProvider
    cfg
    server
    downloadsDir
    ollamaTunnelPort
    storageGroup
    user
    ;
  client = config.host.pki.clients.pinepods-ollama;
  serverName = aiProvider.host.web.services.ollama.internal.serverName;
in
{
  config = lib.mkIf (cfg != null) {
    assertions = [
      {
        assertion = aiProvider != null && aiProvider.host.realm == config.host.realm;
        message = "PinePods and its Ollama provider must be in the same realm.";
      }
      {
        assertion = aiProvider != null && aiProvider.host.ollama != null;
        message = "The PinePods AI provider must enable Ollama.";
      }
      {
        assertion =
          aiProvider != null && builtins.hasAttr cfg.adDetectionModel (aiProvider.host.ollama.models or { });
        message = "PinePods must select a model advertised by its Ollama provider.";
      }
    ];

    host.pki.clients.pinepods-ollama = {
      category = "internal";
      commonName = "pinepods.${config.networking.hostName}";
      materializations.default.restartUnits = [ "stunnel.service" ];
    };

    services.stunnel = {
      enable = true;
      logLevel = lib.mkDefault "warning";
      user = null;
      group = null;
      clients.pinepods-ollama = {
        accept = "127.0.0.1:${toString ollamaTunnelPort}";
        connect = "${serverName}:443";
        cert = client.materializations.default.certificatePath;
        key = client.materializations.default.keyPath;
        checkHost = serverName;
        sni = serverName;
        CAFile = "${config.host.pki.authority.rootCaCertificate}";
        verifyChain = true;
        OCSPaia = false;
      };
    };

    host.storage.claims.media.attachments.pinepods-ai = { };
    systemd.tmpfiles.rules = [
      "d /var/lib/pinepods-ai 0750 ${user} ${storageGroup} - -"
    ];

    systemd.services.stunnel = {
      wants = [ "sops-install-secrets.service" ];
      after = [ "sops-install-secrets.service" ];
    };
    systemd.services.pinepods-ai = {
      description = "PinePods transcription worker";
      wantedBy = [ "multi-user.target" ];
      environment = {
        HF_HOME = "/var/lib/pinepods-ai";
        WHISPER_MODEL = "base";
        WHISPER_DEVICE = "cpu";
        WHISPER_COMPUTE_TYPE = "int8";
      };
      serviceConfig = {
        User = user;
        Group = storageGroup;
        ExecStart = "${server.ai}/bin/pinepods-ai --host 127.0.0.1 --port 8100";
        Restart = "on-failure";
        RestartSec = 5;
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectHome = true;
        ProtectSystem = "strict";
        ReadWritePaths = [ "/var/lib/pinepods-ai" ];
        InaccessiblePaths = [ pinepodsModel.dataDir ];
        BindReadOnlyPaths = [ "${downloadsDir}:/opt/pinepods/downloads" ];
      };
    };
  };
}
