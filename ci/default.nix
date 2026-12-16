{
  checks,
  hosts,
  lib,
}:
let
  darwinSystem = "aarch64-darwin";
  nixosSystem = "x86_64-linux";
  nixosBuildHosts = removeAttrs hosts.nixos [
    # builder1 covers the shared builder profile.
    "builder2"
    "builder3"
    # prx2-lab covers the shared Proxmox node profile.
    "prx3-lab"
  ];
  # Both system builds use the distributed builder pool. Darwin checks run locally on mmini.
  mkTarget =
    {
      attr,
      name,
      diff_machine ? "",
    }:
    {
      inherit name diff_machine;
      targets = [ ".#${attr}" ];
      os = "nix-ci";
    };
  checkEntries =
    system: groups:
    let
      entry = label: names: {
        name = "${label} (${system})";
        targets = map (name: ".#checks.${system}.${name}") names;
        os = if system == darwinSystem then "nix-ci-darwin" else "nix-ci";
      };
    in
    lib.optional (groups.batch != [ ]) (entry "Other checks" groups.batch)
    ++ map (name: entry name [ name ]) groups.nixosTests;
  mkNixosTarget =
    name: _module:
    mkTarget {
      attr = "nixosConfigurations.${name}.config.system.build.toplevel";
      diff_machine = name;
      name = "${name} (${nixosSystem})";
    };
  mkDarwinTarget =
    name: _spec:
    mkTarget {
      attr = "darwinConfigurations.${name}.system";
      diff_machine = name;
      name = "${name} (${darwinSystem})";
    };
  mkDarwinVmTarget =
    name: _spec:
    mkTarget {
      attr = "darwinConfigurations.${name}.config.virtualisation.vmVariant.system.build.toplevel";
      name = "darwin vm ${name} (${darwinSystem})";
    };
  builds =
    lib.mapAttrsToList mkNixosTarget nixosBuildHosts
    ++ lib.mapAttrsToList mkDarwinTarget hosts.darwin
    ++ lib.mapAttrsToList mkDarwinVmTarget (removeAttrs hosts.darwin [ "mair" ])
    ++ [
      # Build the Tart runner without downloading the macOS restore image.
      (mkTarget {
        attr = "darwinConfigurations.mair.config.system.build.vmSsh";
        name = "darwin vm runner (${darwinSystem})";
      })
      (mkTarget {
        attr = "nixosConfigurations.builder1.config.system.build.vm";
        name = "nixos vm builder1 (${nixosSystem})";
      })
      (mkTarget {
        attr = "nixosConfigurations.builder1.config.virtualisation.vmVariant.virtualisation.host.pkgs.qemu";
        name = "nixos vm qemu (${nixosSystem})";
      })
      (mkTarget {
        attr = "packages.aarch64-darwin.qemu-host-package";
        name = "nixos vm qemu (aarch64-darwin)";
      })
      (mkTarget {
        attr = "packages.${nixosSystem}.disko-install";
        name = "disko-install (${nixosSystem})";
      })
      (mkTarget {
        attr = "nixosConfigurations.builder1.config.virtualisation.proxmox.iso";
        name = "nixos vm proxmox iso (${nixosSystem})";
      })
    ];
in
{
  build.include = builds;
  check.include = lib.concatLists (lib.mapAttrsToList checkEntries checks);
  diffTargets = builtins.listToAttrs (
    map (entry: lib.nameValuePair entry.diff_machine entry.name) (
      builtins.filter (entry: entry.diff_machine != "") builds
    )
  );
}
