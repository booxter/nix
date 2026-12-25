{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.host.nix.builder;
  capacity = pkgs.writeTextDir "nix-builder.prom" ''
    # HELP host_observability_nix_builder_configured_slots Configured concurrent Nix build slots.
    # TYPE host_observability_nix_builder_configured_slots gauge
    host_observability_nix_builder_configured_slots{collector="cgroup"} ${toString config.nix.settings.max-jobs}
  '';
in
{
  config = lib.mkIf (cfg != null && config.host.observability.enable) {
    host.observability.nodeExporter.textfile.directories.nix-builder-capacity = toString capacity;
  };
}
