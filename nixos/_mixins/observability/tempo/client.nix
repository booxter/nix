{ config, lib, ... }:
let
  inherit (import ../../../../inventory/telemetry.nix) tempo;
  client = config.host.pki.clients.tempo.materializations.default;
  paths = import ./paths.nix;
in
{
  imports = [ ./socket.nix ];

  config = lib.mkIf config.host.observability.tracing.enable {
    services.alloy.enable = true;
    host.observability.prometheusEndpoints.alloy = {
      port = 12346;
      upstream = "http://127.0.0.1:12345/metrics";
    };
    environment.etc."alloy/traces.alloy".text = import ./pipeline.nix {
      endpoint = "https://tempo.${config.host.network.lanDomain}:${toString tempo.port}";
      caFile = config.host.pki.authority.rootCaCertificate;
      certFile = "/run/credentials/alloy.service/tempo-client.crt";
      keyFile = "/run/credentials/alloy.service/tempo-client.key";
      httpEndpoint = if config.host.observability.tracing.http.enable then paths.httpEndpoint else null;
    };

    host.pki.clients.tempo = {
      category = "observability";
      secretPrefix = "observability/clients/tempo";
      materializations.default.restartUnits = [ "alloy.service" ];
    };
    systemd.services.alloy = {
      wants = [ "sops-install-secrets.service" ];
      after = [ "sops-install-secrets.service" ];
      serviceConfig.LoadCredential = [
        "tempo-client.crt:${client.certificatePath}"
        "tempo-client.key:${client.keyPath}"
      ];
    };
  };
}
