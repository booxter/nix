{
  lib,
  fleetInventory,
  nixosConfigurations,
}:
let
  hosts = lib.filterAttrs (_: host: host.platform == "nixos") fleetInventory.hosts;
  realms = lib.groupBy (name: hosts.${name}.realm) (builtins.attrNames hosts);
  jobsFor = name: nixosConfigurations.${name}.config.host.maintenance.jobs;
in
# Retain hosts with no jobs. Other jobs can require them to stay available.
lib.mapAttrs (_: names: {
  inherit (fleetInventory.maintenance) windows;
  hosts = lib.genAttrs names jobsFor;
}) realms
