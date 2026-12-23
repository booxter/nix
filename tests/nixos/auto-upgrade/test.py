# ruff: noqa: F821
# The NixOS test driver supplies machine and subtest.

machine.start()
machine.wait_for_unit("multi-user.target")
with subtest("an upgrade outside its slot skips the build and guards"):
    machine.succeed("date --set '2026-11-28 05:14:00'")
    machine.succeed("systemctl start nixos-upgrade", timeout=10)
    machine.fail("test -e /run/guard-starts")

with subtest("an upgrade can activate while its slot is open"):
    machine.succeed("date --set '2026-11-28 05:20:00'; touch /run/playback-idle")
    machine.succeed("systemctl start nixos-upgrade")
    machine.succeed("test -s /run/guard-starts")

with subtest("a build finishing late cannot activate outside its slot"):
    machine.succeed("touch /run/slow-build")
    machine.fail("systemctl start nixos-upgrade")
    machine.succeed(
        "journalctl -u nixos-upgrade --since '2026-11-28 05:46:00' "
        "| grep 'Outside the allocated upgrade window'"
    )
    machine.succeed("systemctl reset-failed nixos-upgrade")

with subtest("a manual switch outside the slot still checks playback"):
    machine.succeed("rm /run/guard-starts")
    machine.succeed("/run/current-system/bin/switch-to-configuration switch")
    machine.succeed("test -s /run/guard-starts")
    machine.succeed("rm /run/guard-starts /run/playback-idle")


def stage_kernel_change():
    machine.succeed(
        "mkdir -p /run/staged-system; "
        "ln -sfn /changed-kernel /run/staged-system/kernel; "
        "ln -sfn /changed-initrd /run/staged-system/initrd; "
        "ln -sfn /changed-modules /run/staged-system/kernel-modules; "
        "ln -sfn /run/staged-system /nix/var/nix/profiles/system"
    )


def finish_reboot_job():
    machine.wait_until_succeeds("test -e /run/systemd/shutdown/scheduled")
    machine.succeed("shutdown -c")
    machine.wait_until_fails("systemctl is-active nixos-reboot-if-needed")


stage_kernel_change()

with subtest("a weekly reboot is skipped on another weekday"):
    machine.succeed("date --set '2026-11-27 03:40:00'")
    machine.succeed("systemctl start nixos-reboot-if-needed", timeout=10)
    machine.fail("test -e /run/guard-starts")

with subtest("deployment leaves a pending timer job alone"):
    machine.succeed("date --set '2026-11-28 03:40:00'")
    machine.succeed("systemctl start --no-block nixos-reboot-if-needed")
    machine.wait_until_succeeds("test -s /run/guard-starts")
    invocation = machine.succeed(
        "systemctl show nixos-reboot-if-needed --property=InvocationID --value"
    )
    machine.succeed(
        "/run/current-system/specialisation/updated/bin/switch-to-configuration test",
        timeout=30,
    )
    assert (
        machine.succeed("systemctl show nixos-reboot-if-needed --property=InvocationID --value")
        == invocation
    )
    assert machine.succeed("cat /run/guard-starts") == "initial\n"
    machine.fail("test -e /run/systemd/shutdown/scheduled")

    machine.succeed("touch /run/playback-idle")
    finish_reboot_job()

with subtest("the next run uses the deployed definition"):
    machine.succeed("systemctl start nixos-reboot-if-needed")
    assert machine.succeed("cat /run/guard-starts") == "initial\nupdated\n"
    finish_reboot_job()

with subtest("a held reboot expires before the window closes"):
    machine.succeed("rm /run/playback-idle /run/guard-starts")
    machine.succeed("date --set '2026-11-28 03:58:57'")
    machine.succeed("systemctl start nixos-reboot-if-needed")
    machine.succeed("test -s /run/guard-starts")
    machine.fail("test -e /run/systemd/shutdown/scheduled")
    machine.succeed("touch /run/playback-idle")
    machine.fail("pgrep -f '[g]uard.py'")

with subtest("starting outside the window does not wait or schedule a reboot"):
    machine.succeed("rm /run/playback-idle /run/guard-starts")
    machine.succeed("date --set '2026-11-28 15:18:45'")
    machine.succeed("systemctl start nixos-reboot-if-needed", timeout=10)
    machine.fail("test -e /run/guard-starts")
    machine.fail("test -e /run/systemd/shutdown/scheduled")

with subtest("the next scheduled night can reboot after an expired hold"):
    machine.succeed("date --set '2026-12-05 03:40:00'")
    machine.succeed("touch /run/playback-idle")
    machine.succeed("systemctl start nixos-reboot-if-needed")
    finish_reboot_job()
