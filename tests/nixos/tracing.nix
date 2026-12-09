{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "tracing";
  nodes.machine = {
    imports = [ ./tracing/collector.nix ];
    virtualisation.memorySize = 2048;
    environment.systemPackages = [
      pkgs.curl
      pkgs.python3
    ];
    environment.etc."trace-helper".source = import ../../nixos/_mixins/media-repair/helper.nix {
      inherit pkgs;
      inherit (pkgs) lib;
      roots."root:test" = "/var/lib/tracing-test";
    };
    users.groups.media = { };
    users.users.media-repair-worker = {
      isSystemUser = true;
      group = "media";
      extraGroups = [ "telemetry" ];
    };
    systemd.tmpfiles.rules = [ "d /var/lib/tracing-test 0755 root root -" ];
  };
  testScript = builtins.readFile ./tracing/test.py;
}
