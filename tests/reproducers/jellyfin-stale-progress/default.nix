# Run with: nix-build tests/reproducers/jellyfin-stale-progress --no-out-link
{
  pkgs ? import (import ../../../.tack).nixpkgs { system = "x86_64-linux"; },
}:
let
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
  name = "jellyfin-stale-progress";
  nodes.machine = {
    services.jellyfin.enable = true;
    environment.systemPackages = [ pkgs.curl ];
    virtualisation.memorySize = 2048;
    virtualisation.diskSize = 4096;
  };

  testScript = ''
    MOVIES = "${movies}"
  ''
  + builtins.readFile ../../nixos/lib/jellyfin.py
  + builtins.readFile ./test.py;
}
