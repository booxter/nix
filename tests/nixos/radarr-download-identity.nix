{ pkgs, ... }:
let
  serverName = "api.radarr.video";
  pki = import ./lib/tls-pki.nix { inherit pkgs serverName; };
in
pkgs.testers.runNixOSTest {
  name = "radarr-download-identity";

  nodes.machine = {
    virtualisation.memorySize = 3072;
    networking.hosts."127.0.0.1" = [ serverName ];
    security.pki.certificateFiles = [ "${pki}/ca.crt" ];
    environment.systemPackages = [
      pkgs.ffmpeg-headless
      pkgs.python3
    ];
    environment.etc."radarr-identity-probe.py".source = ./radarr-download-identity/probe.py;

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
      settings.auth.apiKey = "radarr-identity-test-key";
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

    with subtest("recover identity after an import with an opaque filename"):
        try:
            print(machine.succeed("python3 /etc/radarr-identity-probe.py", timeout=180))
        except Exception:
            print(machine.succeed("journalctl -u radarr -n 150 --no-pager"))
            raise
  '';
}
