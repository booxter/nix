{
  inputs,
  pki,
  monitor,
}:
{ config, lib, ... }:
let
  endpoints = [
    "node_exporter"
    "cgroup"
    "workstation-tunnel"
  ];
in
{
  imports = [
    inputs.sops-nix.nixosModules.sops
    ./sops.nix
    ../../../common/_mixins/observability/node-exporter.nix
    ../../../nixos/_mixins/observability/node-exporter.nix
    ../../../nixos/_mixins/observability/cgroup.nix
    ../../../nixos/_mixins/observability/prometheus-endpoints.nix
    ../../../nixos/_mixins/workstation/identities.nix
    ../../../nixos/_mixins/workstation/metrics.nix
    ./workstation-tunnel.nix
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
    testSupport.sops.sources = lib.mergeAttrsList (
      map (name: {
        "prometheus-mtls-${name}-server-crt" = "${pki}/server.crt";
        "prometheus-mtls-${name}-server-key" = "${pki}/server.key";
      }) endpoints
    );
    users.users.operator.isNormalUser = true;
  };
}
