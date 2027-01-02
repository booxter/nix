{ pki, producer }:
{ lib, ... }:
{
  imports = [
    ../../../nixos/_mixins/observability/ingestion.nix
    ../../../nixos/_mixins/observability/loki/server.nix
    ../../../nixos/_mixins/observability/tempo
  ];
  options.host = {
    observability.server = lib.mkOption { default = { }; };
    realm = lib.mkOption { default = "home"; };
    web.services = lib.mkOption { type = lib.types.attrs; };
    pki.authority.rootCaCertificate = lib.mkOption { default = "${pki}/ca.crt"; };
    pki.clients = lib.mkOption { type = lib.types.attrs; };
    observability.prometheusEndpoints = lib.mkOption { type = lib.types.attrs; };
  };
  config = {
    _module.args.fleetInventory.hosts.${producer}.realm = "home";
    services.nginx = {
      enable = true;
      virtualHosts = lib.genAttrs [ "internal-https-loki" "internal-https-tempo" ] (name: {
        serverName = "ingest.test";
        onlySSL = true;
        listen = [
          {
            addr = "127.0.0.1";
            port = if name == "internal-https-loki" then 10444 else 11444;
            ssl = true;
          }
        ];
        sslCertificate = "${pki}/server.crt";
        sslCertificateKey = "${pki}/server.key";
      });
    };
  };
}
