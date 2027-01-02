{
  inputs,
  pki,
  monitor,
}:
{ config, lib, ... }:
{
  imports = [
    inputs.sops-nix.nixosModules.sops
    ./sops.nix
    ../../../common/_mixins/observability/node-exporter.nix
    ../../../nixos/_mixins/observability/node-exporter.nix
    ../../../nixos/_mixins/observability/cgroup.nix
    ../../../nixos/_mixins/observability/prometheus-endpoints.nix
    ../../../nixos/zoltar/identities.nix
    ./zoltar-tunnel.nix
  ];
  options.host = {
    hardware.isLaptop = lib.mkOption { default = false; };
    site.lan.reservations.fana.address = lib.mkOption { default = monitor; };
    network.certificateDnsNames = lib.mkOption { default = [ config.networking.hostName ]; };
    observability.enable = lib.mkOption { default = true; };
    observability.server = lib.mkOption { default = null; };
    pki.authority.rootCaCertificate = lib.mkOption { default = "${pki}/ca.crt"; };
    pki.certificates = lib.mkOption { type = lib.types.attrs; };
    username = lib.mkOption { default = "operator"; };
  };
  config = {
    _module.args.fleetInventory.observability = import ../../../inventory/observability.nix {
      inherit lib;
      disks = { };
      hosts.${config.networking.hostName} = {
        platform = "nixos";
        realm = "home";
      };
    };
    host.observability.nodeExporter.mtls.enable = true;
    testSupport.sops.sources = {
      prometheusNodeExporterServerCrt = "${pki}/server.crt";
      prometheusNodeExporterServerKey = "${pki}/server.key";
      prometheus-mtls-cgroup-server-crt = "${pki}/server.crt";
      prometheus-mtls-cgroup-server-key = "${pki}/server.key";
      prometheus-mtls-zoltar-tunnel-server-crt = "${pki}/server.crt";
      prometheus-mtls-zoltar-tunnel-server-key = "${pki}/server.key";
    };
    users.users.operator.isNormalUser = true;
  };
}
