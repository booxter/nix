{ pkgs, ... }:
let
  roots."root:downloads" = "/srv/downloads";
  helper = import ../../nixos/_mixins/media-repair/helper.nix {
    inherit pkgs roots;
    inherit (pkgs) lib;
  };
in
pkgs.testers.runNixOSTest {
  name = "repairr-bluray";
  containers.machine = {
    environment.systemPackages = [ pkgs.ffmpeg-full ];
  };
  testScript = ''
    machine.start()
    print(machine.succeed("${pkgs.python3}/bin/python ${./repairr-bluray.py} ${helper}"))
  '';
}
