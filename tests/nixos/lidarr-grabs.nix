{ pkgs, ... }:
let
  python = pkgs.python3.withPackages (ps: [ ps.bencode-py ]);
in
pkgs.testers.runNixOSTest {
  name = "lidarr-grabs";
  containers.machine = {
    imports = [ (import ./lib/lidarr.nix { inherit pkgs; }) ];
    services.lidarr.settings.auth.apiKey = "lidarr-grabs-test-key";
    systemd.tmpfiles.rules = [ "d /srv/downloads 0777 root root -" ];
  };
  testScript = ''
    machine.start()
    machine.wait_for_unit("nginx.service")
    machine.wait_for_open_port(8686)
    try:
        print(machine.succeed("PYTHONPATH=${./lib/servarr} ${python}/bin/python ${./lidarr-grabs.py}", timeout=180))
    except Exception:
        print(machine.succeed("journalctl -u lidarr -n 120 --no-pager"))
        raise
  '';
}
