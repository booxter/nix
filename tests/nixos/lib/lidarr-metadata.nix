{ pkgs }:
let
  serverName = "api.lidarr.audio";
  pki = import ./tls-pki.nix { inherit pkgs serverName; };
in
{
  inherit serverName;
  ca = "${pki}/ca.crt";
  virtualHost = {
    forceSSL = true;
    sslCertificate = "${pki}/server.crt";
    sslCertificateKey = "${pki}/server.key";
    locations."= /api/v0.4/artist/11111111-1111-4111-8111-111111111111".alias =
      ../nfs-btrfs-reflink/lidarr-artist.json;
    locations."= /api/v0.4/album/22222222-2222-4222-8222-222222222222".alias =
      ../nfs-btrfs-reflink/lidarr-album.json;
  };
}
