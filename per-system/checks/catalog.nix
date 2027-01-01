{
  appSet,
  fleetInventory,
  inputs,
  maintenancePlanner,
  outputs,
  pkgs,
  system,
  ...
}:
let
  inherit (pkgs) lib;
  inputNixosTests =
    lib.concatMapAttrs
      (inputName: tests: lib.mapAttrs' (name: test: lib.nameValuePair "${inputName}-${name}" test) tests)
      {
        lolek = inputs.lolek.lib.nixosTests {
          inherit system;
          package = pkgs.lolek;
        };
        motion-captcha-bot = lib.filterAttrs (name: _: lib.hasPrefix "nixos-" name) (
          inputs.motion-captcha-bot.checks.${system} or { }
        );
      };
  topologyChecks = import ./topo {
    inherit
      fleetInventory
      lib
      pkgs
      ;
  };
  pythonQualityCheck = import ./python-quality.nix { inherit lib pkgs; };
  nixosTests = import ../../tests { inherit inputs pkgs; } // inputNixosTests;
  batchChecks =
    appSet.packages
    // topologyChecks
    // (import ../../apps/settings-schemas.nix { inherit pkgs; }).checks
    // {
      python-quality = pythonQualityCheck;
      maintenance-planner = maintenancePlanner;
      maintenance-schedules = pkgs.runCommand "maintenance-schedules" { } ''
        mkdir inventory
        ln -s ${../../inventory/maintenance-schedules.json} inventory/maintenance-schedules.json
        ${appSet.packages.maint-show}/bin/maint-show
        touch "$out"
      '';
      tack-update =
        let
          source = lib.fileset.toSource {
            root = ../..;
            fileset = lib.fileset.unions [
              ../../.github/scripts
              ../../apps/settings-schemas.json
              (lib.fileset.fileFilter (file: file.hasExt "json") ../../apps/package-updates)
            ];
          };
        in
        pkgs.runCommand "tack-update"
          {
            nativeBuildInputs = [
              pkgs.git
              pkgs.nodejs_24
              pkgs.nix
              pkgs.patch
            ];
            TACK_BIN = lib.getExe' pkgs.tack-json "tack";
            SUMMARY_BIN = lib.getExe pkgs.flake-input-update-summary;
          }
          ''
            export HOME="$TMPDIR"
            export NIX_REMOTE="local?root=$TMPDIR/store"
            node --test ${source}/.github/scripts/tests/tack.integration.cjs
            touch "$out"
          '';
      agent-mcp = import ./agent-mcp.nix { inherit lib pkgs; };
      inherit (pkgs)
        auth-request
        codex-launcher
        gpclient
        letterboxd-sync
        media-repair-contracts
        pass-idle
        proxmox-bootstrap
        ssh-device
        ssh-ticket
        ssh-ticket-yubikey
        ;
      check-commit-message = pkgs.callPackage ../../hm/_mixins/dev/scm/pkgs/check-commit-message { };
      hardware-signing = import ./hardware-signing.nix { inherit pkgs; };
      claude-statusline = pkgs.callPackage ../../hm/_mixins/dev/agents/claude/statusline { };
      claude-worktree = pkgs.callPackage ../../hm/_mixins/dev/agents/claude/worktree { };
      darwin-etc = import ./darwin-etc.nix { inherit inputs lib pkgs; };
      darwin-tmpfiles = import ./darwin-tmpfiles.nix { inherit lib pkgs; };
      ssh-agent-pin = import ./ssh-agent-pin { inherit pkgs; };
      shelfmark-config-package = pkgs.callPackage ../../nixos/_mixins/shelfmark/applier { };
      bazarr-config-package = pkgs.callPackage ../../nixos/_mixins/bazarr/package { };
      settings-schema = pkgs.callPackage ./settings-schema.nix { };
      pass-indicator = import ./pass-indicator.nix { inherit pkgs; };
      nr = pkgs.callPackage ../../hm/_mixins/dev/nix/pkgs/nr { };
      nixpkgs-runners = pkgs.callPackage ../../hm/_mixins/remote-control/pkgs { };
    }
    // lib.optionalAttrs pkgs.stdenv.hostPlatform.isDarwin {
      inherit (pkgs) nix-builder-metrics;
      home-split-dns = pkgs.callPackage ../../darwin/_mixins/networking/pkgs/home-split-dns { };
      launchd-certificates = import ./launchd-certificates { inherit inputs lib pkgs; };
      sudo-agent = import ./sudo-agent { inherit pkgs; };
    }
    // lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
      systemd-nix = import ./systemd-nix.nix { inherit inputs pkgs; };
      systemd-nix-fleet = pkgs.linkFarm "systemd-nix-fleet" (
        lib.mapAttrsToList (name: host: {
          name = "${name}.json";
          path = host.config.system.build.systemdNixReport;
        }) outputs.nixosConfigurations
      );
      pinepods-config-package = pkgs.callPackage ../../nixos/_mixins/pinepods/package { };
      aurral-config-package = pkgs.callPackage ../../nixos/_mixins/aurral/package { };
      inherit (pkgs) media-repair-planner oomd;
      repairr-package = pkgs.repairr;
      nv-gpconnect = pkgs.callPackage ../../nixos/nv/pkgs/gpconnect {
        interface = "lo";
        portalFile = "/run/secrets/gpclient/portal";
        port = 38080;
      };
    };
  collisions = lib.intersectLists (builtins.attrNames batchChecks) (builtins.attrNames nixosTests);
in
assert lib.assertMsg (collisions == [ ]) (
  "Checks cannot belong to both the batch and NixOS test groups: "
  + lib.concatStringsSep ", " collisions
);
{
  all = batchChecks // nixosTests;
  inherit batchChecks nixosTests;
}
