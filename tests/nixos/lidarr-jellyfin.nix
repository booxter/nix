{
  pkgs,
  populated ? false,
  ...
}:
let
  metadata = import ./lib/lidarr-metadata.nix { inherit pkgs; };
in
pkgs.testers.runNixOSTest {
  name = "lidarr-jellyfin" + pkgs.lib.optionalString populated "-artist";
  containers.machine = {
    services.lidarr = {
      enable = true;
      package = pkgs.lidarr;
      settings.auth.apiKey = "reflink-test-api-key";
    };
    services.jellyfin.enable = true;
    # The two hosts mount the same music at different paths.
    systemd.services.jellyfin.serviceConfig.BindReadOnlyPaths = [
      "/mnt/media/library/music:/srv/music"
    ];
    environment.etc."artist.nfo".text = "<artist><name>Reflink Artist</name></artist>";

    networking.hosts."127.0.0.1" = [ metadata.serverName ];
    security.pki.certificateFiles = [ metadata.ca ];
    services.nginx = {
      enable = true;
      virtualHosts.${metadata.serverName} = metadata.virtualHost;

      # Keep the notification body for diagnostics. Jellyfin accepts unknown paths.
      commonHttpConfig = ''
        log_format updates escape=none '$request $status $request_body';
      '';
      virtualHosts.localhost = {
        listen = [
          {
            addr = "127.0.0.1";
            port = 18096;
          }
        ];
        locations."/".proxyPass = "http://127.0.0.1:8096";
        extraConfig = "access_log /run/nginx/updates.log updates;";
      };
    };

    environment.systemPackages = [
      pkgs.curl
      pkgs.ffmpeg-headless
      pkgs.python3
    ];
    environment.etc."arr_import.py".source = ./nfs-btrfs-reflink/arr-import.py;
    systemd.tmpfiles.rules = [
      "d /mnt/media/library/music 0755 lidarr lidarr -"
      "d /mnt/media/torrents/lidarr 0755 lidarr lidarr -"
    ];
  };

  testScript =
    builtins.readFile ./lib/jellyfin.py
    + builtins.readFile ./lib/jellyfin-music.py
    + "populated = ${if populated then "True" else "False"}\n"
    + builtins.readFile ./lidarr-jellyfin/test.py;
}
