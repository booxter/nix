{ inputs, pkgs }:
let
  pki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "machine";
    clients = {
      scraper = "prometheus-node-scraper";
      renewed = "prometheus-node-scraper";
      writer = "loki.machine";
      sync = "wg-home-dns-sync.pki";
      upload = "jellyfin-upload-policy.srvarr";
      laptop = "sketchybar-jellyfin.mair";
      desktop = "sketchybar-jellyfin.mmini";
    };
  };
in
pkgs.testers.runNixOSTest {
  name = "exporter-access";
  containers.machine = { lib, ... }: {
    imports = [
      inputs.sops-nix.nixosModules.sops
      ./lib/sops.nix
      ../../common/_mixins/observability/node-exporter.nix
      ../../nixos/_mixins/observability/node-exporter.nix
      ../../nixos/_mixins/observability/prometheus-endpoints.nix
    ];
    options.host = {
      network.certificateDnsNames = lib.mkOption { default = [ "machine" ]; };
      observability.enable = lib.mkOption { default = true; };
      observability.server = lib.mkOption { default = null; };
      pki.authority.rootCaCertificate = lib.mkOption { default = "${pki}/ca.crt"; };
      pki.certificates = lib.mkOption { type = lib.types.attrs; };
    };
    config = {
      host.observability.nodeExporter.mtls.enable = true;
      host.observability.prometheusEndpoints =
        lib.mapAttrs
          (_: port: {
            inherit port;
            upstream = "http://127.0.0.1:9101/metrics";
          })
          {
            jellyfin = 9594;
            wg-home = 9586;
          };
      services.nginx.virtualHosts.fixture = {
        listen = [
          {
            addr = "127.0.0.1";
            port = 9101;
          }
        ];
        locations."/metrics".return = "200 'sample 1'";
      };
      testSupport.sops.sources = {
        prometheusNodeExporterServerCrt = "${pki}/server.crt";
        prometheusNodeExporterServerKey = "${pki}/server.key";
        prometheus-mtls-jellyfin-server-crt = "${pki}/server.crt";
        prometheus-mtls-jellyfin-server-key = "${pki}/server.key";
        prometheus-mtls-wg-home-server-crt = "${pki}/server.crt";
        prometheus-mtls-wg-home-server-key = "${pki}/server.key";
      };
    };
  };
  testScript = ''
    machine.start()
    machine.wait_for_unit("nginx.service")
    machine.wait_for_unit("prometheus-node-exporter.service")
    for port, readers in [(9100, []), (9594, ["upload", "laptop", "desktop"]), (9586, ["sync"])]:
        for role in ["scraper", "renewed", "writer", "sync", "upload", "laptop", "desktop", None]:
            curl = f"curl -fsS --max-time 5 --cacert ${pki}/ca.crt --resolve machine:{port}:127.0.0.1"
            if role:
                curl += f" --cert ${pki}/{role}.crt --key ${pki}/{role}.key"
            request = curl + f" https://machine:{port}/metrics -o /dev/null"
            if role in ["scraper", "renewed", *readers]:
                machine.succeed(request)
            else:
                machine.fail(request)
  '';
}
