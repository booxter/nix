{ pkgs, ... }:
let
  probe = path: {
    unitConfig.RequiresMountsFor = path;
    serviceConfig = {
      Type = "oneshot";
      ExecStartPre = "${pkgs.coreutils}/bin/mkdir -p ${path}";
      ExecStart = "${pkgs.coreutils}/bin/touch ${path}/upload-started";
    };
  };
in
pkgs.testers.runNixOSTest {
  name = "storage-mount-guards";

  nodes.machine = {
    imports = [ ../../nixos/_mixins/storage/mount-guards.nix ];

    virtualisation.fileSystems = {
      "/bulk" = {
        device = "none";
        fsType = "tmpfs";
        options = [
          "noauto"
          "x-systemd.automount"
        ];
      };
      "/media" = {
        device = "/bulk";
        fsType = "none";
        options = [
          "bind"
          "noauto"
        ];
      };
    };

    systemd.services = {
      direct = probe "/bulk/cache";
      bound = probe "/media";
      ordinary = probe "/var/lib/ordinary";
    };
    systemd.tmpfiles.rules = [ "d /var/lib/ordinary 0755 root root - -" ];
  };

  testScript = ''
    machine.start()
    machine.wait_for_unit("multi-user.target")

    with subtest("A masked storage mount blocks direct and bind-mounted consumers"):
        machine.succeed("systemctl stop bulk.automount")
        machine.succeed("systemctl mask --runtime bulk.mount")
        machine.fail("systemctl start direct.service")
        machine.fail("systemctl start bound.service")
        machine.fail("test -e /bulk/cache/upload-started")
        machine.fail("test -e /media/upload-started")
        machine.succeed("systemctl start ordinary.service")

    with subtest("An automount cannot stand in for the masked filesystem"):
        machine.succeed("systemctl unmask --runtime bulk.mount")
        machine.succeed("systemctl start bulk.automount")
        machine.succeed("systemctl mask --runtime bulk.mount")
        machine.succeed("mountpoint -q /bulk")
        machine.fail("systemctl start direct.service")
        machine.fail("systemctl start bound.service")

    with subtest("Consumers start once the storage mount is available"):
        machine.succeed("systemctl unmask --runtime bulk.mount")
        machine.succeed("systemctl start direct.service bound.service")
        machine.succeed("test -e /bulk/cache/upload-started")
        machine.succeed("test -e /media/upload-started")
  '';
}
