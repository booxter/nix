# Run with: nix-build tests/reproducers/jellyfin-stale-progress --no-out-link
# Add --arg patched false to verify the failure on the stock server.
{
  pkgs ? import (import ../../../.tack).nixpkgs { system = "x86_64-linux"; },
  patched ? true,
}:
let
  patchedJellyfin = pkgs.jellyfin.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [
      ../../../patches/jellyfin-scope-playback-reports.patch
      ../../../patches/jellyfin-job-owned-transcoding-info.patch
      ../../../patches/jellyfin-preserve-play-method.patch
    ];
  });
  movies =
    pkgs.runCommand "jellyfin-progress-movies" { nativeBuildInputs = [ pkgs.ffmpeg-headless ]; }
      ''
        mkdir "$out"
        for title in Earlier Current; do
          ffmpeg -v error -f lavfi -i testsrc2=size=160x120:rate=12 \
            -t 12 -c:v mpeg4 "$out/$title.mkv"
        done
      '';
in
pkgs.testers.runNixOSTest {
  name = "jellyfin-stale-progress-${if patched then "patched" else "stock"}";
  nodes.machine = {
    services.jellyfin.enable = true;
    services.jellyfin.package = if patched then patchedJellyfin else pkgs.jellyfin;
    environment.systemPackages = [ pkgs.curl ];
    virtualisation.memorySize = 2048;
    virtualisation.diskSize = 4096;
  };

  testScript = ''
    MOVIES = "${movies}"
    PATCHED = ${if patched then "True" else "False"}
  ''
  + builtins.readFile ../../nixos/lib/jellyfin.py
  + builtins.readFile ./test.py;
}
