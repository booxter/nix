{ pkgs, ... }:
let
  inherit (pkgs) lib;
  mcpHost = "arr-mcp.test";
  serverPki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = mcpHost;
  };
  radarrPki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "api.radarr.video";
  };
  sonarrPki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "*.sonarr.tv";
  };
  key = "reflink-test-api-key";
  caller = "synthetic-mcp-fixture-token-not-a-real-secret";
  fixture =
    pkgs.runCommand "arr-mcp-test-video.mkv" { nativeBuildInputs = [ pkgs.ffmpeg-headless ]; }
      ''
        ffmpeg -v error -f lavfi -i color=c=blue:s=64x64:r=2 \
          -f lavfi -i sine=frequency=440:sample_rate=8000 \
          -t 2 -c:v mpeg4 -c:a aac -f matroska "$out"
      '';
  manager = {
    enable = true;
    settings.auth.apiKey = key;
  };
in
pkgs.testers.runNixOSTest {
  name = "arr-mcp";

  containers.machine = {
    imports = [ ../../nixos/_mixins/arr-mcp ];
    services.radarr = manager;
    services.sonarr = manager;
    services.jellyfin.enable = true;
    services.arr-mcp = {
      enable = true;
      allowedHosts = [ mcpHost ];
      callerHashFile = toString (
        pkgs.writeText "arr-mcp-test-hash" "sha256:${builtins.hashString "sha256" caller}"
      );
      backends = {
        radarr = {
          url = "http://127.0.0.1:7878";
          apiKeyFile = toString (pkgs.writeText "arr-mcp-test-radarr-key" key);
        };
        sonarr = {
          url = "http://127.0.0.1:8989";
          apiKeyFile = toString (pkgs.writeText "arr-mcp-test-sonarr-key" key);
        };
        jellyfin = {
          url = "http://127.0.0.1:8096";
          apiKeyFile = "/run/jellyfin-test-user-token";
        };
      };
    };
    systemd.services.arr-mcp.wantedBy = lib.mkForce [ ];
    networking.hosts."127.0.0.1" = [
      mcpHost
      "api.radarr.video"
      "skyhook.sonarr.tv"
      "services.sonarr.tv"
    ];
    security.pki.certificateFiles = [
      "${serverPki}/ca.crt"
      "${radarrPki}/ca.crt"
      "${sonarrPki}/ca.crt"
    ];
    environment.systemPackages = [
      pkgs.curl
      pkgs.python3
    ];
    systemd.tmpfiles.rules = [
      "d /mnt/media/library/movies 0777 root root -"
      "d /mnt/media/library/series 0777 root root -"
      "d /mnt/media/torrents/radarr 0777 root root -"
      "d /mnt/media/torrents/sonarr 0777 root root -"
    ];
    services.nginx = {
      enable = true;
      virtualHosts = {
        ${mcpHost} = {
          forceSSL = true;
          sslCertificate = "${serverPki}/server.crt";
          sslCertificateKey = "${serverPki}/server.key";
          locations = {
            "/" = {
              return = "404";
            };
            "= /mcp" = {
              proxyPass = "http://127.0.0.1:6060";
              recommendedProxySettings = true;
              extraConfig = ''
                proxy_buffering off;
                proxy_read_timeout 120s;
                access_log off;
              '';
            };
          };
        };
        "api.radarr.video" = {
          forceSSL = true;
          sslCertificate = "${radarrPki}/server.crt";
          sslCertificateKey = "${radarrPki}/server.key";
          locations."= /v1/movie/1".alias = ./nfs-btrfs-reflink/radarr-metadata.json;
        };
        "skyhook.sonarr.tv" = {
          serverAliases = [ "services.sonarr.tv" ];
          forceSSL = true;
          sslCertificate = "${sonarrPki}/server.crt";
          sslCertificateKey = "${sonarrPki}/server.key";
          locations."= /v2/tvdb/shows/eng/1/official".alias = ./nfs-btrfs-reflink/sonarr-metadata.json;
          locations."= /v1/dailyseries".return = "200 '[]'";
        };
      };
    };
  };

  testScript = ''
    machine.start()
    machine.wait_for_unit("nginx.service")
    machine.wait_for_open_port(7878)
    machine.wait_for_open_port(8989)
    machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8096/Startup/FirstUser")
    machine.succeed(
        "install -m644 ${fixture} '/mnt/media/torrents/radarr/Reflink Movie (2020).mkv'",
        "install -m644 ${fixture} '/mnt/media/torrents/sonarr/Reflink Series S01E01.mkv'",
        "${lib.getExe pkgs.python3} ${./nfs-btrfs-reflink/arr-import.py} radarr --no-hardlinks",
        "${lib.getExe pkgs.python3} ${./nfs-btrfs-reflink/arr-import.py} sonarr --no-hardlinks",
        "${lib.getExe pkgs.python3} ${./arr-mcp/setup.py}",
    )
    machine.succeed("systemctl start arr-mcp.service")
    machine.wait_for_unit("arr-mcp.service")
    machine.wait_for_open_port(6060)
    machine.succeed(
        "ss -H -ltn 'sport = :6060' | grep -F '127.0.0.1:6060'",
        "${lib.getExe pkgs.python3} ${./arr-mcp/check.py}",
    )
  '';
}
