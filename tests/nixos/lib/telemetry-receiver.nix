{ pki, producer }:
{ lib, ... }:
let
  inherit (import ../../../inventory/web-services.nix) fana;
in
{
  imports = [
    ../../../nixos/_mixins/web/options.nix
    ../../../nixos/_mixins/web/local-model.nix
    ../../../nixos/_mixins/web/internal-https.nix
    ../../../nixos/_mixins/observability/ingestion.nix
    ../../../nixos/_mixins/observability/loki/server.nix
    ../../../nixos/_mixins/observability/tempo
  ];
  options.host = {
    observability.server = lib.mkOption { default = { }; };
    realm = lib.mkOption { default = "home"; };
    web.api = lib.mkOption { default = { }; };
    network.lanDomain = lib.mkOption { default = "test"; };
    hardware.isLaptop = lib.mkOption { default = false; };
    pki.certificates = lib.mkOption { type = lib.types.attrs; };
    pki.authority.rootCaCertificate = lib.mkOption { default = "${pki}/ca.crt"; };
    pki.clients = lib.mkOption { type = lib.types.attrs; };
    observability.prometheusEndpoints = lib.mkOption { type = lib.types.attrs; };
  };
  options.sops.secrets = lib.mkOption {
    type = lib.types.attrs;
    apply = lib.mapAttrs (
      name: secret:
      secret
      // {
        path = if lib.hasSuffix "-crt" name then "${pki}/server.crt" else "${pki}/server.key";
      }
    );
  };
  config = {
    _module.args.fleetInventory.hosts.${producer}.realm = "home";
    host.web.services = lib.genAttrs [ "loki" "tempo" ] (name: fana.${name}.declaration);
  };
}
