# ruff: noqa: F821
# The NixOS test driver supplies machine and subtest.

machine.start()
machine.wait_for_unit("multi-user.target")
machine.succeed("date --set '2026-11-28 03:40:00'")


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

with subtest("deployment leaves a pending timer job alone"):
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
    machine.succeed("date --set '2026-11-28 06:28:57'")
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
