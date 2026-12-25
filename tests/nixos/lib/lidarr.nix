{ pkgs, ... }:
let
  serverName = "api.lidarr.audio";
  pki = import ./tls-pki.nix { inherit pkgs serverName; };
in
{
  networking.hosts."127.0.0.1" = [ serverName ];
  security.pki.certificateFiles = [ "${pki}/ca.crt" ];
  environment.etc = {
    "lidarr-artist.json".source = ../nfs-btrfs-reflink/lidarr-artist.json;
    "lidarr-album.json".source = ../nfs-btrfs-reflink/lidarr-album.json;
  };
  services.nginx = {
    enable = true;
    virtualHosts.${serverName} = {
      forceSSL = true;
      sslCertificate = "${pki}/server.crt";
      sslCertificateKey = "${pki}/server.key";
      locations."/".proxyPass = "http://127.0.0.1:18080";
    };
  };
  services.lidarr = {
    enable = true;
    package = pkgs.lidarr;
  };
  systemd.tmpfiles.rules = [ "d /srv/music 0755 lidarr lidarr -" ];
}
