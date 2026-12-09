{ pkgs, ... }:
let
  pki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "*.sonarr.tv";
  };
in
pkgs.testers.runNixOSTest {
  name = "arr-otel";

  nodes.machine = {
    imports = [
      ./tracing/collector.nix
      (import ../../nixos/_mixins/servarr/options.nix { name = "sonarr"; })
      (import ../../nixos/_mixins/servarr/tracing.nix { name = "sonarr"; })
    ];
    virtualisation.memorySize = 4096;
    virtualisation.cores = 2;
    environment.systemPackages = [ pkgs.curl ];
    host.sonarr.tracing.enable = true;
    networking.hosts."127.0.0.1" = [
      "skyhook.sonarr.tv"
      "services.sonarr.tv"
    ];
    security.pki.certificateFiles = [ "${pki}/ca.crt" ];

    services.sonarr = {
      enable = true;
      package = pkgs.sonarr;
      settings.auth.apiKey = "arr-otel-api-key";
    };
    services.nginx.virtualHosts."skyhook.sonarr.tv" = {
      serverAliases = [ "services.sonarr.tv" ];
      forceSSL = true;
      sslCertificate = "${pki}/server.crt";
      sslCertificateKey = "${pki}/server.key";
      locations."/".proxyPass = "http://127.0.0.1:18080";
      locations."= /v1/dailyseries".return = "200 '${builtins.toJSON [ ]}'";
    };
    environment.etc."arr-otel-fixtures.json".text = builtins.toJSON {
      "/v2/tvdb/shows/eng/1/official" = ./nfs-btrfs-reflink/sonarr-metadata.json;
    };
    systemd.services.test-metadata = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig.ExecStart = "${pkgs.python3}/bin/python ${./arr-otel/metadata.py}";
    };
    systemd.services.sonarr.environment.OTEL_BSP_SCHEDULE_DELAY = "100";

  };

  testScript = builtins.readFile ./arr-otel/test.py;
}
