# ruff: noqa: F821
# The NixOS test driver supplies machine and subtest.

from datetime import timedelta


def prepare_source(candidate):
    machine.succeed(
        "mkdir -p /run/source/.tack /run/build-gate",
        "chgrp nixbld /run/build-gate",
        "chmod 770 /run/build-gate",
        "mkfifo -m 644 /run/build-gate/release",
        "cp /etc/upgrade-tack.nix /run/source/.tack/default.nix",
        "cp /etc/upgrade-flake.nix /run/source/flake.nix",
        f"echo {candidate} > /run/source/candidate",
    )


machine.start()
machine.wait_for_unit("multi-user.target")
with subtest("the execution budget excludes reboot recovery"):
    plan = machine.succeed("cat /etc/maintenance-metrics/plan.prom")
    assert 'nixos_maintenance_planned_duration_seconds{maintenance_job="reboot"} 2400' in plan
original = machine.succeed("readlink -f /run/current-system").strip()
candidate = machine.succeed("readlink -f /run/current-system/specialisation/updated").strip()
profile = "/nix/var/nix/profiles/system"
metric = "/var/lib/prometheus-node-exporter-textfile/auto-upgrade/nixos-upgrade.prom"
machine.succeed(f"ln -sfn {original} {profile}")
prepare_source(candidate)


def start_build(scenario):
    machine.succeed(f"printf %s {scenario} > /run/source/.tack/scenario")
    machine.succeed("systemctl start --no-block nixos-upgrade")
    machine.wait_until_succeeds("test -s /run/build-gate/ready", timeout=30)


def finish_build(result="ok"):
    machine.succeed("rm /run/build-gate/ready")
    machine.succeed(f"echo {result} > /run/build-gate/release", timeout=10)
    machine.wait_until_succeeds(
        "systemctl show nixos-upgrade -p ActiveState --value | grep -Ex 'inactive|failed'"
    )


def check_skipped():
    machine.fail("systemctl is-failed nixos-upgrade")
    machine.fail(f"test -e {metric}")
    assert machine.succeed(f"readlink -f {profile}").strip() == original
    assert machine.succeed("readlink -f /run/current-system").strip() == original


with subtest("the local Monday starts a new week across New Year and DST"):
    for moment, due in (
        ("2026-12-28 05:30", False),
        ("2027-01-04 05:30", True),
        ("2027-03-08 04:30", True),  # Still Sunday in New York.
        ("2027-03-08 05:30", False),
        ("2027-03-15 04:30", True),
        ("2027-03-22 04:30", False),
    ):
        machine.succeed("rm -f /run/cycle-ran", f"date --utc --set '{moment}'")
        machine.succeed("systemctl start cycle-test")
        assert (machine.execute("test -e /run/cycle-ran")[0] == 0) == due, moment

with subtest("a vacation or closed slot skips the build and guards"):
    for moment in ("2026-11-27 05:20:00", "2026-11-28 05:14:00"):
        machine.succeed(f"date --set '{moment}'")
        machine.succeed("systemctl start nixos-upgrade", timeout=10)
        machine.fail("test -e /run/guard-starts")
        check_skipped()

machine.succeed("date --set '2026-11-28 05:20:00'; touch /run/playback-idle")
with subtest("a build error fails the unit"):
    start_build("broken")
    finish_build("fail")
    machine.succeed("systemctl is-failed nixos-upgrade")
    machine.fail(f"test -e {metric}")
    machine.succeed("systemctl reset-failed nixos-upgrade")

with subtest("a hold introduced during the build skips activation"):
    start_build("held")
    machine.succeed("touch /run/hold")
    finish_build()
    check_skipped()
    machine.succeed("rm /run/hold")

with subtest("a late build cannot activate even if the next night's slot is open"):
    for scenario, finish in (
        ("late", "2026-11-28 05:46:00"),
        ("next-night", "2026-11-29 05:20:00"),
    ):
        machine.succeed("date --set '2026-11-28 05:20:00'")
        start_build(scenario)
        machine.succeed(f"date --set '{finish}'")
        finish_build()
        check_skipped()

# Reuse the completed build to exercise activation without pausing Nix again.
with subtest("playback resuming after admission vetoes the switch without waiting"):
    machine.succeed("date --set '2026-11-28 05:20:00'; touch /run/resume-playback")
    machine.fail("systemctl start nixos-upgrade", timeout=20)
    machine.fail("test -e /run/playback-idle")
    machine.fail(f"test -e {metric}")
    assert machine.succeed("readlink -f /run/current-system").strip() == original
    machine.succeed("systemctl reset-failed nixos-upgrade")
    machine.succeed("rm /run/resume-playback; touch /run/playback-idle")

with subtest("a running language tag refresh vetoes a direct switch without waiting"):
    refresh = "jellyfin-language-tags-refresh.service"
    machine.succeed(f"systemctl start --no-block {refresh}")
    machine.wait_until_succeeds(
        f"systemctl show {refresh} -p ActiveState --value | grep -x activating"
    )
    machine.fail(f"{candidate}/bin/switch-to-configuration switch", timeout=10)
    assert machine.succeed("readlink -f /run/current-system").strip() == original
    machine.succeed(f"systemctl stop {refresh}")

with subtest("an admitted switch can finish after the slot closes under a reboot-only hold"):
    machine.succeed("touch /run/delay-activation /run/reboot-hold")
    machine.succeed("date --set '2026-11-28 05:20:00'")
    machine.succeed("systemctl start nixos-upgrade")
    machine.succeed(f"grep '^node_nixos_upgrade_last_success_time_seconds ' {metric}")
    assert machine.succeed("date +%H:%M").strip() >= "05:46"
    assert machine.succeed("readlink -f /run/current-system").strip() == candidate
    machine.succeed("rm /run/delay-activation /run/reboot-hold")

with subtest("a failed upgrade preserves the previous success timestamp"):
    last_success = machine.succeed(f"cat {metric}")
    machine.succeed("date --set '2026-11-29 05:20:00'")
    start_build("broken-after-success")
    finish_build("fail")
    machine.succeed("systemctl is-failed nixos-upgrade")
    assert machine.succeed(f"cat {metric}") == last_success
    machine.succeed("systemctl reset-failed nixos-upgrade")

with subtest("a manual switch outside the slot still checks playback"):
    machine.succeed("rm /run/guard-starts")
    machine.succeed("date --set '2026-11-28 05:46:00'")
    machine.succeed(f"{original}/bin/switch-to-configuration switch")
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


stage_kernel_change()

with subtest("a weekly reboot waits for its own slot after the upgrade"):
    for moment in ("2026-11-26 05:55:00", "2026-11-28 05:44:00", "2026-11-28 06:25:00"):
        machine.succeed(f"date --set '{moment}'")
        machine.succeed("systemctl start nixos-reboot-if-needed", timeout=10)
        machine.fail("test -e /run/guard-starts")

with subtest("deployment leaves a pending timer job alone"):
    machine.succeed("date --set '2026-11-28 05:55:00'")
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
    # Roll back the staged kernel while the guard is busy so the VM can stay up.
    machine.succeed(f"ln -sfn /run/booted-system {profile}")
    machine.succeed("touch /run/playback-idle")
    machine.wait_until_succeeds(
        "systemctl show nixos-reboot-if-needed -p ActiveState --value | grep -x inactive"
    )
    assert set(machine.succeed("cat /run/guard-starts").splitlines()) == {"initial"}

with subtest("a busy refresh defers reboot until the 40-minute slot closes"):
    stage_kernel_change()
    machine.succeed("rm /run/guard-starts", f"systemctl start --no-block {refresh}")
    machine.succeed("date --set '2026-11-28 06:24:56'")
    machine.succeed("systemctl start nixos-reboot-if-needed", timeout=15)
    assert machine.succeed("cat /run/guard-starts") == "updated\n"
    assert machine.succeed("date +%H:%M").strip() == "06:25"
    machine.succeed(f"systemctl stop {refresh}")

with subtest("starting outside the window does not wait or schedule a reboot"):
    machine.succeed("rm /run/guard-starts")
    machine.succeed("date --set '2026-11-28 15:18:45'")
    machine.succeed("systemctl start nixos-reboot-if-needed", timeout=10)
    machine.fail("test -e /run/guard-starts")

with subtest("the next scheduled night can reboot immediately in the last minute"):
    machine.succeed("date --set '2026-12-05 06:24:05'")
    machine.succeed("systemctl start --no-block nixos-reboot-if-needed")
    # QEMU exits on reboot. A delayed shutdown would miss this deadline.
    machine.wait_for_shutdown(timeout=timedelta(seconds=45))

with subtest("a combined upgrade switches on an unchanged kernel"):
    machine.start()
    machine.wait_for_unit("multi-user.target")
    combined = f"{original}/specialisation/combined"
    machine.succeed(f"{combined}/bin/switch-to-configuration test")
    prepare_source(candidate)
    machine.succeed("date --set '2026-11-28 05:20:00'; touch /run/playback-idle")
    start_build("combined")
    finish_build()
    assert machine.succeed("readlink -f /run/current-system").strip() == candidate

with subtest("the extra ten minutes of recovery do not extend upgrade admission"):
    machine.succeed(f"{combined}/bin/switch-to-configuration test")
    stage_kernel_change()
    machine.succeed("ln -sfn /run/staged-system /run/booted-system")
    machine.succeed(f"ln -sfn {original} {profile}")
    machine.succeed("date --set '2026-11-28 05:46:00'")
    machine.succeed("systemctl start nixos-upgrade", timeout=10)
    assert machine.succeed(f"readlink -f {profile}").strip() == original

with subtest("a combined upgrade reboots immediately for a changed kernel"):
    machine.succeed("date --set '2026-11-28 05:44:05'")
    machine.succeed("systemctl start --no-block nixos-upgrade")
    machine.wait_for_shutdown(timeout=timedelta(seconds=45))
