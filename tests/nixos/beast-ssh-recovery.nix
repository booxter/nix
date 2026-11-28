{ pkgs, ... }:
let
  keys = pkgs.runCommand "beast-ssh-recovery-test-key" { nativeBuildInputs = [ pkgs.openssh ]; } ''
    mkdir -p "$out"
    ssh-keygen -q -t ed25519 -N "" -C test-client -f "$out/client"
  '';
  ssh = "ssh -i /etc/ssh-test-key -o UserKnownHostsFile=/dev/null -o StrictHostKeyChecking=no -o ConnectTimeout=2 root@machine";
in
pkgs.testers.runNixOSTest {
  name = "beast-ssh-recovery";

  nodes.client.environment.etc."ssh-test-key" = {
    source = "${keys}/client";
    mode = "0600";
  };
  nodes.machine = {
    imports = [ ../../nixos/beast/ssh.nix ];
    services.openssh.enable = true;
    users.users.root.openssh.authorizedKeys.keyFiles = [ "${keys}/client.pub" ];
    virtualisation.fileSystems."/missing" = {
      device = "/dev/disk/by-label/missing";
      fsType = "ext4";
      options = [ "x-systemd.device-timeout=3s" ];
    };
  };

  testScript = ''
    from datetime import timedelta

    start_all()
    client.wait_for_unit("multi-user.target")
    with subtest("normal SSH remains usable after a required volume fails"):
        client.wait_until_succeeds(
            "${ssh} systemctl is-active emergency.target", timeout=timedelta(seconds=60)
        )
        client.succeed("${ssh} systemctl is-active sshd.service")
        client.fail("${ssh} findmnt /missing")
  '';
}
