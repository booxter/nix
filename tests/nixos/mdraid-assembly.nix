{ pkgs, ... }:
let
  inherit (pkgs) lib;
in
pkgs.testers.runNixOSTest {
  name = "mdraid-assembly";

  nodes.machine = {
    imports = [
      ../../nixos/_mixins/hardware/storage.nix
      ../../nixos/_mixins/hardware/mdraid.nix
    ];

    options.host = {
      maintenance.holds = lib.mkOption {
        type = lib.types.attrsOf lib.types.anything;
        default = { };
      };
      observability = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
        };
        nodeExporter.textfile.periodicProducers = lib.mkOption {
          type = lib.types.attrsOf lib.types.anything;
          default = { };
        };
      };
    };

    config = {
      host.hardware.storage.mdraid.enable = true;
      virtualisation.emptyDiskImages = [
        256
        256
      ];
      environment.systemPackages = [ pkgs.mdadm ];
    };
  };

  testScript = ''
    machine.start()
    machine.wait_for_unit("multi-user.target")
    machine.succeed(
        "mdadm --create /dev/md/assembly-test --metadata=1.2 --level=1 "
        "--raid-devices=2 --uuid=11112222:33334444:55556666:77778888 "
        "--name=assembly-test --homehost=machine --run /dev/vdb /dev/vdc"
    )
    machine.wait_until_succeeds("! grep -Eq 'resync|recovery' /proc/mdstat")
    machine.succeed(
        "mkfs.ext4 /dev/md/assembly-test; mkdir /data; "
        "mount /dev/md/assembly-test /data; echo preserved > /data/payload; "
        "umount /data; mdadm --stop /dev/md/assembly-test; modprobe -r raid1 md_mod"
    )

    with subtest("udev assembles the array without preloaded RAID modules"):
        machine.succeed(
            "udevadm trigger --action=add /sys/class/block/vdb /sys/class/block/vdc; "
            "udevadm settle"
        )
        machine.wait_until_succeeds("test -b /dev/md/assembly-test", timeout=30)
        machine.succeed("mount /dev/md/assembly-test /data")
        assert machine.succeed("cat /data/payload").strip() == "preserved"
  '';
}
