{
  config,
  lib,
  pkgs,
  ...
}:
{
  host.nix.nixpkgs.additional-builders = lib.filter (
    builder: builder.hostName == "linux-builder"
  ) config.nix.buildMachines;

  nix.linux-builder = {
    enable = true;
    maxJobs = 4;
    package = pkgs.darwin.linux-builder-vz;
    # Both backends name their incompatible data disks nixos.qcow2.
    workingDirectory = "/var/lib/linux-builder-vz";
    # Keep the cached Rosetta-enabled guest and schedule x86 jobs on native builders.
    systems = [ "aarch64-linux" ];
    supportedFeatures = [
      "benchmark"
      "big-parallel"
      "kvm"
      "nixos-test"
    ];
    config.virtualisation.cores = 8;
    config.virtualisation.diskSize = lib.mkForce (40 * 1024);
    config.virtualisation.memorySize = lib.mkForce (16 * 1024);
    config.virtualisation.vz.nestedVirtualization = true;
    config.virtualisation.vz.idleTimeout = 10 * 60;
  };

  launchd.daemons.linux-builder = lib.mkIf config.nix.linux-builder.enable {
    serviceConfig = {
      StandardOutPath = "/var/log/nix-darwin/linux-builder.log";
      StandardErrorPath = "/var/log/nix-darwin/linux-builder.log";
    };
  };

  system.activationScripts.preActivation.text = lib.mkIf config.nix.linux-builder.enable (
    lib.mkBefore ''
      /usr/sbin/pkgutil --pkg-info com.apple.pkg.RosettaUpdateAuto >/dev/null 2>&1 || /usr/sbin/softwareupdate --install-rosetta --agree-to-license
    ''
  );
}
