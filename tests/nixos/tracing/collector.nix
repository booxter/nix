{
  config,
  pkgs,
  ...
}:
let
  paths = import ../../../nixos/_mixins/observability/tempo/paths.nix;
  pki = import ../lib/tls-pki.nix {
    inherit pkgs;
    serverName = "tempo.test";
    clientName = "alloy-test";
  };
in
{
  imports = [ ../../../nixos/_mixins/observability/tempo/socket.nix ];
  host.observability.tracing.enable = true;
  networking.hosts."127.0.0.1" = [ "tempo.test" ];

  # Reserve Loki's gRPC port before Tempo starts, as on the monitoring host.
  systemd.sockets.loki-grpc.listenStreams = [ "127.0.0.1:9095" ];
  systemd.services.loki-grpc.serviceConfig.ExecStart = "${pkgs.coreutils}/bin/sleep infinity";
  systemd.services.tempo = {
    requires = [ "loki-grpc.socket" ];
    after = [ "loki-grpc.socket" ];
  };
  services.tempo = {
    enable = true;
    settings = import ../../../nixos/_mixins/observability/tempo/settings.nix;
  };
  environment.etc."alloy/traces.alloy".text =
    import ../../../nixos/_mixins/observability/tempo/pipeline.nix
      {
        endpoint = "https://tempo.test";
        caFile = "${pki}/ca.crt";
        certFile = "${pki}/client.crt";
        keyFile = "${pki}/client.key";
        httpEndpoint = if config.host.observability.tracing.http.enable then paths.httpEndpoint else null;
      };
  services.nginx = {
    enable = true;
    virtualHosts."tempo.test" = {
      forceSSL = true;
      sslCertificate = "${pki}/server.crt";
      sslCertificateKey = "${pki}/server.key";
      extraConfig = ''
        ssl_client_certificate ${pki}/ca.crt;
        ssl_verify_client on;
      '';
      locations."/".proxyPass = "http://127.0.0.1:4319";
    };
  };
}
