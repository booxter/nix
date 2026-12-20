{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.host.watchstate;
  jellyfin = config.host.jellyfin;
  libraryPath = if jellyfin == null then null else "${jellyfin.media.mountPoint}/library";
  absolutePath = lib.types.strMatching "^/.*";
  atomicFileWrites = pkgs.python3Packages.callPackage ../../../pkgs/atomic-file-writes {
    inherit (pkgs) pythonRuffCheckHook;
  };
  port = 8080;
in
{
  imports = [
    ./assertions.nix
    ./auth.nix
    ./backups.nix
    ./reconcile.nix
    ./webhook.nix
    ./service.nix
    ./web.nix
  ];

  options.host.watchstate = lib.mkOption {
    type = lib.types.nullOr (
      lib.types.submodule {
        options.backendUrl = lib.mkOption {
          type = lib.types.str;
          default = "https://${config.host.web.services.jellyfin.public.hostName}";
          description = "Jellyfin URL reachable from WatchState.";
        };
        options.settings = lib.mkOption {
          inherit (pkgs.formats.json { }) type;
          description = "Shared backend policy validated against WatchState's backend specification.";
        };
        options.backupStagingDirectory = lib.mkOption {
          type = absolutePath;
          description = "Directory where WatchState archives are staged for Restic.";
        };
      }
    );
    default = null;
    description = "WatchState media synchronization service configuration.";
  };

  config._module.args.watchstateModel = {
    inherit cfg jellyfin libraryPath;
    backupStagingDirectory = if cfg == null then null else cfg.backupStagingDirectory;
    dataDirectory = "/var/lib/watchstate";
    localUrl = "http://127.0.0.1:${toString port}";
    server = pkgs.callPackage ./packages/server { };
    tools = pkgs.callPackage ./packages/tools { inherit atomicFileWrites; };
  };
}
