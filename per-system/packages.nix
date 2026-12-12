{
  appSet,
  inputs,
  lib,
  pkgs,
  plainPkgs,
  system,
  ...
}:
{
  codex = pkgs.codex;
  letterboxd-sync = pkgs.letterboxd-sync;
  fleet-tools = appSet.packages.deploy;
  pki-certificates = appSet.packages.issue-internal-service-cert;
  shelfmark-config = pkgs.callPackage ../nixos/_mixins/shelfmark/applier { };
  jellyfin-config = pkgs.callPackage ../nixos/_mixins/jellyfin/applier { };
  servarr-config = pkgs.callPackage ../nixos/_mixins/servarr/applier { };
  seerr-config = pkgs.callPackage ../nixos/_mixins/seerr/applier { };
  seerr-settings-schema = pkgs.callPackage ../nixos/_mixins/seerr/schema { };

  inherit (pkgs) openssh-yubikey ssh-device;

  qemu-host-package = plainPkgs.qemu;
}
// lib.optionalAttrs (system == "x86_64-linux") {
  inherit (pkgs) opentelemetry-dotnet-instrumentation;
  inherit (inputs.disko.packages.${system}) disko-install;
}
