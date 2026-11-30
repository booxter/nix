{ inputs, pkgs }:
let
  jellyfin = inputs.self.nixosConfigurations.beast.config.services.jellyfin.package;
  serverNames = [
    "api.themoviedb.org"
    "www.theaudiodb.com"
  ];
  certificates = pkgs.lib.genAttrs serverNames (
    serverName: import ./lib/tls-pki.nix { inherit pkgs serverName; }
  );
  fixtures =
    pkgs.runCommand "jellyfin-artwork-fixtures" { nativeBuildInputs = [ pkgs.ffmpeg-headless ]; }
      ''
        mkdir "$out"
        ffmpeg -v error -f lavfi -i color=c=blue:s=64x64:r=1 -t 2 -c:v mpeg4 "$out/movie.mkv"
        ffmpeg -v error -f lavfi -i color=c=red:s=64x96 -frames:v 1 -threads 1 "$out/poster.png"
        ffmpeg -v error -f lavfi -i color=c=green:s=96x64 -frames:v 1 -threads 1 "$out/backdrop.png"
        ffmpeg -v error -f lavfi -i color=c=yellow:s=64x96 -frames:v 1 -threads 1 "$out/custom.png"
        for title in Missing Custom Unchanged Late Partial Unavailable; do
          ffmpeg -v error -f lavfi -i sine=frequency=440 -t 2 -c:a flac \
            -metadata title=Track -metadata artist='Fixture Artist' \
            -metadata album_artist='Fixture Artist' -metadata album="$title" \
            "$out/$title.flac"
        done
      '';
in
pkgs.testers.runNixOSTest {
  name = "jellyfin-artwork";

  nodes.machine = {
    virtualisation = {
      cores = 4;
      diskSize = 8192;
      memorySize = 3072;
    };
    networking.hosts."127.0.0.1" = serverNames;
    security.pki.certificateFiles = map (name: "${certificates.${name}}/ca.crt") serverNames;
    # The probe advances the VM clock to exercise the real refresh interval.
    services.timesyncd.enable = false;
    environment.systemPackages = [
      pkgs.curl
      pkgs.python3
    ];
    environment.etc."jellyfin-artwork-probe.py".source = ./jellyfin-artwork/probe.py;

    services.jellyfin = {
      enable = true;
      package = jellyfin;
    };
    services.nginx = {
      enable = true;
      virtualHosts = pkgs.lib.genAttrs serverNames (name: {
        forceSSL = true;
        sslCertificate = "${certificates.${name}}/server.crt";
        sslCertificateKey = "${certificates.${name}}/server.key";
        locations."/".proxyPass = "http://127.0.0.1:18080";
      });
    };

    systemd.services.jellyfin-artwork-fixture = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig.ExecStart = "${pkgs.python3}/bin/python3 /etc/jellyfin-artwork-probe.py serve ${fixtures}";
    };
    systemd.tmpfiles.rules = map (name: "d /srv/${name} 0777 root root -") [
      "movies"
      "shows"
      "music"
    ];
  };

  testScript = ''
    start_all()
    machine.wait_for_unit("nginx.service")
    machine.wait_for_unit("jellyfin-artwork-fixture.service")
    machine.wait_for_open_port(8096)
    machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8096/health | grep -qx Healthy")

    with subtest("replacement and periodic refresh recover missing artwork"):
        try:
            print(machine.succeed("python3 /etc/jellyfin-artwork-probe.py check ${fixtures}", timeout=360))
        except Exception:
            print(machine.succeed("journalctl -u jellyfin -u jellyfin-artwork-fixture -u nginx -n 200 --no-pager"))
            raise
  '';
}
