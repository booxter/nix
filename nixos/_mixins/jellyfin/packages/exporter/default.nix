{
  buildGoModule,
  fetchFromGitHub,
  lib,
}:
buildGoModule rec {
  pname = "jellyfin-exporter";
  # The fork carries playback metrics not yet released upstream; follow develop
  # until an upstream release includes them.
  version = "1.5.0-unstable-2026-12-02";
  rev = "86ea1b6eed196f3d4017ccca91d96e54bf8c1502";

  src = fetchFromGitHub {
    owner = "booxter";
    repo = "jellyfin_exporter";
    inherit rev;
    sha256 = "03imd1fwg8kp1w3z50qqfqvn133w3lkb6j8lw5k7qqbp21rswyqm";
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
