{ pkgs, ... }:
let
  fixtures =
    pkgs.runCommand "jellyfin-remote-playback-fixtures"
      { nativeBuildInputs = [ pkgs.ffmpeg-headless ]; }
      ''
        mkdir "$out"
        ffmpeg -v error \
          -f lavfi -i testsrc2=s=128x96:r=10 \
          -f lavfi -i sine=frequency=440:sample_rate=44100 \
          -t 3 -c:v mpeg4 -c:a aac "$out/movie.mp4"
        ffmpeg -v error -f lavfi -i sine=frequency=440:sample_rate=44100 \
          -t 3 -c:a flac "$out/track.flac"
      '';
in
pkgs.testers.runNixOSTest {
  name = "jellyfin-remote-playback";

  containers.machine = {
    services.jellyfin.enable = true;
    environment.systemPackages = [
      pkgs.curl
      pkgs.ffmpeg-headless
    ];
  };

  testScript = ''
    FIXTURES = "${fixtures}"
  ''
  + builtins.readFile ./lib/jellyfin.py
  + builtins.readFile ./lib/jellyfin-music.py
  + builtins.readFile ./jellyfin-remote-playback/test.py;
}
