{
  buildGoModule,
  fetchFromGitHub,
  lib,
}:
buildGoModule rec {
  pname = "jellyfin-exporter";
  # The fork carries playback metrics not yet released upstream; follow develop
  # until an upstream release includes them.
  version = "1.5.0-unstable-2026-11-28";
  rev = "240c73f23ac8dd976c08f9c0a9df2a5e295ba6db";

  src = fetchFromGitHub {
    owner = "booxter";
    repo = "jellyfin_exporter";
    inherit rev;
    sha256 = "0i27n38i52kvmhss79jaf2n97r8kvd6hs19x6x6dvz2gkfj0mj1c";
  };

  vendorHash = "sha256-p/6wv5XExUg1B8G2RiXXGAwxWyoIXmB4Y63hNGFRZJs=";

  ldflags = [
    "-s"
    "-w"
  ];

  meta = {
    description = "Prometheus exporter for Jellyfin metrics";
    homepage = "https://github.com/booxter/jellyfin_exporter";
    changelog = "https://github.com/booxter/jellyfin_exporter/commit/${rev}";
    license = lib.licenses.asl20;
    mainProgram = "jellyfin_exporter";
    platforms = lib.platforms.unix;
  };
}
