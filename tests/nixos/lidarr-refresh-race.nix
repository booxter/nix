{ pkgs, ... }:
let
  probe = ./lidarr-refresh-race/probe.py;
in
pkgs.testers.runNixOSTest {
  name = "lidarr-refresh-race";

  containers.machine = {
    imports = [ (import ./lib/lidarr.nix { inherit pkgs; }) ];
    services.lidarr.settings.auth.apiKey = "lidarr-refresh-test-key";
  };

  testScript = ''
    machine.start()
    machine.wait_for_unit("nginx.service")
    machine.wait_for_open_port(8686)
    try:
        print(machine.succeed("${pkgs.python3}/bin/python ${probe}", timeout=180))
        # Artist refresh catches album failures and can still complete successfully.
        machine.fail(
            "journalctl -u lidarr --no-pager "
            "| grep -E 'UNIQUE constraint failed: (AlbumReleases|Tracks)'"
        )
    except Exception:
        print(machine.succeed("journalctl -u lidarr -u nginx -n 200 --no-pager"))
        raise
  '';
}
