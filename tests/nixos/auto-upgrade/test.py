# ruff: noqa: F821
# The NixOS test driver supplies machine and subtest.

machine.start()
machine.wait_for_unit("multi-user.target")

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
    machine.fail("test -e /run/reboot-ran")

    machine.succeed("touch /run/playback-idle")
    machine.wait_until_succeeds("test -e /run/reboot-ran")
    machine.wait_until_fails("systemctl is-active nixos-reboot-if-needed")

with subtest("the next run uses the deployed definition"):
    machine.succeed("rm /run/reboot-ran")
    machine.succeed("systemctl start nixos-reboot-if-needed")
    assert machine.succeed("cat /run/guard-starts") == "initial\nupdated\n"
    machine.succeed("test -e /run/reboot-ran")
