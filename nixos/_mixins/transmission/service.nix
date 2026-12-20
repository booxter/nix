{
  config,
  lib,
  pkgs,
  transmissionModel,
  ...
}:
let
  model = transmissionModel;
  inherit (model) cfg;
in
{
  config = lib.mkIf (cfg != null && model.vpnNamespace != null) {
    services.transmission = {
      enable = true;
      package = pkgs.transmission_4;
      inherit (model) group;
      home = cfg.stateDir;
      openPeerPorts = true;
      settings = {
        anti-brute-force-enabled = true;
        anti-brute-force-threshold = 10;
        # One failed write in the shared cache can stall every download.
        # https://github.com/transmission/transmission/issues/5797
        # Upstream removed the cache in https://github.com/transmission/transmission/pull/8669
        cache-size-mb = 0;
        compact-view = true;
        download-dir = model.completeDir;
        download-queue-size = 100;
        encryption = 1;
        incomplete-dir = model.incompleteDir;
        lpd-enabled = false;
        message-level = 3;
        # Pending download handshakes share this budget with incoming and seeding peers.
        peer-limit-global = 1024;
        peer-port = cfg.vpn.peerPort;
        pex-enabled = true;
        port-forwarding-enabled = false;
        rpc-authentication-required = false;
        rpc-bind-address = model.vpnNamespace.namespaceAddress;
        rpc-host-whitelist = "${config.networking.hostName},${config.services.avahi.settings.server.host-name}.local";
        rpc-whitelist = "127.0.0.1,192.168.*,10.*";
        sort-mode = "progress";
        torrent_complete_verify_enabled = true;
        umask = "002";
        watch-dir = model.watchDir;
        watch-dir-enabled = true;
      }
      // lib.optionalAttrs (cfg.uploadLimit != null) {
        speed-limit-up = cfg.uploadLimit.initialKBytesPerSecond;
        speed-limit-up-enabled = true;
      };
      inherit (model) user;
    };

    systemd.services.transmission.serviceConfig = {
      IOSchedulingPriority = 7;
      LimitNOFILE = 65536;
      Restart = "on-failure";
      # nixpkgs binds both download-dir and incomplete-dir into the service's
      # RootDirectory. When incomplete-dir is a child of download-dir, Linux
      # treats completion moves across those bind mount points as EXDEV, so
      # Transmission falls back to copy+delete for large files.
      # TODO: Report and fix this in the nixpkgs Transmission module.
      BindPaths = lib.mkForce (
        let
          settings = config.services.transmission.settings;
          incompleteDirNeedsOwnBind =
            settings.incomplete-dir-enabled
            && settings.incomplete-dir != settings.download-dir
            && !lib.hasPrefix "${settings.download-dir}/" settings.incomplete-dir;
        in
        [
          model.stateDir
          settings.download-dir
          "/run"
        ]
        ++ lib.optional incompleteDirNeedsOwnBind settings.incomplete-dir
        ++ lib.optional (
          settings.watch-dir-enabled && settings.trash-original-torrent-files
        ) settings.watch-dir
      );
    };
  };
}
