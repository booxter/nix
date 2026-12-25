{ pkgs, ... }:
let
  serverName = "api.radarr.video";
  pki = import ./lib/tls-pki.nix { inherit pkgs serverName; };
in
pkgs.testers.runNixOSTest {
  name = "radarr-download-identity";

  containers.machine = {
    networking.hosts."127.0.0.1" = [ serverName ];
    security.pki.certificateFiles = [ "${pki}/ca.crt" ];
    environment.systemPackages = [
      pkgs.ffmpeg-headless
      (pkgs.python3.withPackages (ps: [ ps.bencode-py ]))
    ];
    environment.etc."radarr-download-identity".source = ./radarr-download-identity;

    services.nginx = {
      enable = true;
      virtualHosts.${serverName} = {
        forceSSL = true;
        sslCertificate = "${pki}/server.crt";
        sslCertificateKey = "${pki}/server.key";
        locations."= /v1/movie/1".alias = ./nfs-btrfs-reflink/radarr-metadata.json;
      };
    };
    services.radarr = {
      enable = true;
      package = pkgs.radarr;
      settings = {
        auth.apiKey = "radarr-identity-test-key";
        log.level = "trace";
      };
    };
    systemd.tmpfiles.rules = [
      "d /srv/movies 0755 radarr radarr -"
      "d /srv/downloads 0777 root root -"
    ];
  };

  testScript = ''
    start_all()
    machine.wait_for_unit("nginx.service")
    machine.wait_for_open_port(7878)

    for case, description in [
        ("history", "recover identity after an import with an opaque filename"),
        ("upgrades", "skip automatic re-grabs of the current torrent but allow manual grabs"),
        ("parser", "parse a movie title and year enclosed together in square brackets"),
        ("languages", "score audio independently of trailing subtitle lists"),
    ]:
        with subtest(description):
            try:
                print(machine.succeed(f"PYTHONPATH=${./lib/servarr} python3 /etc/radarr-download-identity/probe.py {case}", timeout=180))
            except Exception:
                print(machine.succeed("journalctl -u radarr -n 150 --no-pager"))
                print(machine.succeed("cat /var/lib/radarr/.config/Radarr/logs/radarr.trace.txt"))
                raise
  '';
}
