{
  appSet,
  autoUpgradeEvaluation,
  fleetInventory,
  inputs,
  pkgs,
  system,
  ...
}:
let
  inherit (pkgs) lib;
  checkedInputs = {
    inherit (inputs)
      lolek
      motion-captcha-bot
      ;
  };
  inputNixosTests = lib.concatMapAttrs (
    inputName: input:
    lib.mapAttrs' (checkName: check: lib.nameValuePair "${inputName}-${checkName}" check) (
      lib.filterAttrs (checkName: _: lib.hasPrefix "nixos-" checkName) (input.checks.${system} or { })
    )
  ) checkedInputs;
  topologyChecks = import ./topo {
    inherit
      autoUpgradeEvaluation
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
    // {
      python-quality = pythonQualityCheck;
      agent-mcp = import ./agent-mcp.nix { inherit lib pkgs; };
      auth-request = pkgs.auth-request;
      check-commit-message = pkgs.callPackage ../../hm/_mixins/dev/scm/pkgs/check-commit-message { };
      hardware-signing = import ./hardware-signing.nix { inherit pkgs; };
      claude-statusline = pkgs.callPackage ../../hm/_mixins/dev/agents/claude/statusline { };
      claude-worktree = pkgs.callPackage ../../hm/_mixins/dev/agents/claude/worktree { };
      codex-launcher = pkgs.codex-launcher;
      darwin-etc = import ./darwin-etc.nix { inherit inputs lib pkgs; };
      darwin-tmpfiles = import ./darwin-tmpfiles.nix { inherit lib pkgs; };
      media-repair-contracts = pkgs.media-repair-contracts;
      letterboxd-sync = pkgs.letterboxd-sync;
      pass-idle = pkgs.pass-idle;
      ssh-device = pkgs.ssh-device;
      ssh-agent-pin = import ./ssh-agent-pin { inherit pkgs; };
      ssh-ticket = pkgs.ssh-ticket;
      ssh-ticket-yubikey = pkgs.ssh-ticket-yubikey;
      shelfmark-config-package = pkgs.callPackage ../../nixos/_mixins/shelfmark/applier { };
      jellyfin-config-package = pkgs.callPackage ../../nixos/_mixins/jellyfin/applier { };
      servarr-config-package = pkgs.callPackage ../../nixos/_mixins/servarr/applier { };
      bazarr-config-package = pkgs.callPackage ../../nixos/_mixins/bazarr/package { };
      bazarr-schema = pkgs.runCommand "bazarr-schema-current" { } ''
        diff -u ${../../nixos/_mixins/bazarr/schema.json} ${
          pkgs.callPackage ../../nixos/_mixins/bazarr/schema.nix { }
        }
        touch "$out"
      '';
      seerr-config-package = pkgs.callPackage ../../nixos/_mixins/seerr/applier { };
      settings-schema = pkgs.callPackage ./settings-schema.nix { };
      aurral-schema = pkgs.runCommand "aurral-schema-current" { } ''
        diff -u ${../../nixos/_mixins/aurral/schema.json} ${
          pkgs.callPackage ../../nixos/_mixins/aurral/schema.nix { }
        }
        touch "$out"
      '';
      pinepods-schema = pkgs.runCommand "pinepods-schema-current" { } ''
        diff -u ${../../nixos/_mixins/pinepods/schema.json} ${
          pkgs.callPackage ../../nixos/_mixins/pinepods/schema.nix { }
        }
        touch "$out"
      '';
      houndarr-schema = pkgs.runCommand "houndarr-schema-current" { } ''
        diff -u ${../../nixos/_mixins/houndarr/schema.json} ${
          pkgs.callPackage ../../nixos/_mixins/houndarr/schema.nix { }
        }
        touch "$out"
      '';
      audiobookshelf-schema = pkgs.runCommand "audiobookshelf-schema-current" { } ''
        diff -u ${../../nixos/_mixins/audiobookshelf/schema.json} ${
          pkgs.callPackage ../../nixos/_mixins/audiobookshelf/schema { }
        }
        touch "$out"
      '';
      servarr-schemas = pkgs.runCommand "servarr-schemas-current" { } ''
        for schema in ${pkgs.callPackage ../../nixos/_mixins/servarr/schema { }}/*.json; do
          diff -u "${../../nixos/_mixins/servarr/schema}/$(basename "$schema")" "$schema"
        done
        touch "$out"
      '';
      jellyfin-schema = pkgs.callPackage ../../nixos/_mixins/jellyfin/schema/check.nix { };
      seerr-schema = (pkgs.callPackage ../../nixos/_mixins/seerr/schema { }).tests.freshness;
      shelfmark-schema = pkgs.runCommand "shelfmark-schema-current" { } ''
        diff -u ${../../nixos/_mixins/shelfmark/schema.json} \
          ${(pkgs.callPackage ../../nixos/_mixins/shelfmark/schema.nix { })}/schema.json
        touch "$out"
      '';
      pass-indicator = import ./pass-indicator.nix { inherit pkgs; };
      proxmox-bootstrap = pkgs.proxmox-bootstrap;
      gpclient = pkgs.gpclient;
      nr = pkgs.callPackage ../../hm/_mixins/dev/nix/pkgs/nr { };
      nixpkgs-runners = pkgs.callPackage ../../hm/_mixins/remote-control/pkgs { };
    }
    // lib.optionalAttrs pkgs.stdenv.hostPlatform.isDarwin {
      home-split-dns = pkgs.callPackage ../../darwin/_mixins/networking/pkgs/home-split-dns { };
      launchd-certificates = import ./launchd-certificates { inherit inputs lib pkgs; };
      sudo-agent = import ./sudo-agent { inherit pkgs; };
    }
    // lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
      pinepods-config-package = pkgs.callPackage ../../nixos/_mixins/pinepods/package { };
      aurral-config-package = pkgs.callPackage ../../nixos/_mixins/aurral/package { };
      oomd = pkgs.oomd;
      memory-reclaim-metrics = pkgs.memory-reclaim-metrics;
      repairr-package = pkgs.repairr;
      nv-gpconnect = pkgs.callPackage ../../nixos/nv/pkgs/gpconnect {
        interface = "lo";
        portalFile = "/run/secrets/gpclient/portal";
        port = 38080;
      };
      media-repair-planner = pkgs.media-repair-planner;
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
