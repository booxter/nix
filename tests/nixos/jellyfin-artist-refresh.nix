{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "jellyfin-artist-refresh";
  containers.machine = {
    services.jellyfin.enable = true;
    environment.etc."artist.nfo".text = "<artist><name>Artist</name></artist>";
    environment.systemPackages = [
      pkgs.curl
      pkgs.ffmpeg-headless
    ];
  };

  testScript =
    builtins.readFile ./lib/jellyfin.py
    + builtins.readFile ./lib/jellyfin-music.py
    + builtins.readFile ./jellyfin-artist-refresh/test.py;
}
