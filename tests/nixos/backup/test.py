# ruff: noqa: F821
# NixOS test-driver globals and Nix-generated constants are prepended at evaluation.

import json
from contextlib import contextmanager


def snapshot_count():
    return len(json.loads(client.succeed("restic-server snapshots --json")))


def cloud_snapshot_count():
    command = (
        f"AWS_ACCESS_KEY_ID={S3_ACCESS_KEY} "
        f"AWS_SECRET_ACCESS_KEY={S3_SECRET_KEY} "
        f"restic -r {CLOUD_REPOSITORY} "
        "--password-file /run/secrets/backup/restic/client/cloud/password "
        "snapshots --json"
    )
    return len(json.loads(server.succeed(command)))


def assert_timer(machine, name, calendar):
    (timer,) = machine.succeed(f"systemctl show {name}.service -p TriggeredBy --value").split()
    machine.wait_for_unit(timer)
    settings = machine.succeed(
        f"systemctl show {timer} -p TimersCalendar -p Persistent -p RandomizedDelayUSec"
    )
    assert f"OnCalendar={calendar}" in settings, settings
    assert "Persistent=no" in settings, settings
    assert "RandomizedDelayUSec=0" in settings, settings


def assert_busy(machine, *units):
    status, message = machine.execute("/etc/check-backups 2>&1")
    assert status == 75, (status, message)
    for unit in units:
        assert unit in message, message


def timing_value(machine, job, metric):
    data = machine.succeed("curl -gfsS 'localhost:9100/metrics?collect[]=textfile'")
    assert "node_textfile_scrape_error 0" in data, data
    assert f'nixos_maintenance_planned_duration_seconds{{maintenance_job="{job}"}}' in data
    prefix = f'nixos_maintenance_{metric}{{maintenance_job="{job}"}} '
    return float(
        next(line.removeprefix(prefix) for line in data.splitlines() if line.startswith(prefix))
    )


@contextmanager
def paused_service(machine, service, preparation=None):
    machine.succeed("touch /run/pause-backup", f"systemctl start --no-block {service}")
    running = preparation or service
    machine.wait_until_succeeds(
        f"systemctl show {running} -p ActiveState --value | grep -x activating"
    )
    if preparation:
        machine.succeed(f"systemctl show {service} -p ActiveState --value | grep -x inactive")
        assert_busy(machine, preparation, service)
    else:
        assert_busy(machine, service)
    try:
        yield
    finally:
        machine.succeed("rm /run/pause-backup")
    machine.wait_until_succeeds("/etc/check-backups", timeout=60)
    machine.succeed(f"systemctl show {service} -p ActiveState --value | grep -x inactive")


def run_guarded(machine, job, service, preparation=None):
    with paused_service(machine, service, preparation):
        started = timing_value(machine, job, "running_start_timestamp_seconds")
        assert started > 0
        if preparation:
            # Hold preparation long enough to distinguish pipeline time from Restic alone.
            machine.succeed("sleep 2")

    machine.wait_until_fails(f"test -e /run/backup-timing-{job}/timing.prom", timeout=10)
    duration = timing_value(machine, job, "last_duration_seconds")
    assert duration > (2 if preparation else 0), duration


def assert_metric(machine, job_name, metric, value):
    metrics = machine.succeed("cat /var/lib/prometheus-node-exporter-textfile/backups/backups.prom")
    matches = [
        line
        for line in metrics.splitlines()
        if line.startswith(metric + "{") and f'backup_job="{job_name}"' in line
    ]
    assert len(matches) == 1, (metric, metrics)
    assert matches[0].endswith(f" {value}"), matches[0]
    return metrics


start_all()
server.wait_for_unit("sshd.service")
server.wait_for_unit("garage.service")
server.wait_for_open_port(3901)
garage_node_id = server.succeed("garage status | tail -n1 | awk '{ print $1 }'")
server.succeed(
    f"garage layout assign -c 100MB -z test {garage_node_id}",
    "garage layout apply --version 1",
    f"garage key import {S3_ACCESS_KEY} {S3_SECRET_KEY} --yes",
    "garage bucket create backups",
    f"garage bucket allow --read --write --owner backups --key {S3_ACCESS_KEY}",
)
server.wait_for_open_port(9000)
client.wait_for_unit("multi-user.target")
client.wait_for_unit("backup-metrics-configured.service")
client.succeed("printf 'first version\\n' > /var/lib/backup-test/source.txt")

with subtest("Kanidm writes an online backup at the planned 01:02 start"):
    client.succeed("date --set 'yesterday 01:01:30'", "systemctl start kanidm")
    backups = "/var/lib/kanidm/backups"
    client.wait_until_succeeds(f"gzip -t {backups}/backup-*.json.gz", timeout=60)
    (archive,) = client.succeed(f"ls {backups}/backup-*.json.gz").split()
    assert client.succeed(f"date -r {archive} +%H:%M").strip() == "01:02"

with (
    subtest("PKI rotation has a daily slot before Restic and holds disruptive maintenance"),
    paused_service(client, "pki-rotate.service"),
):
    assert_timer(client, "pki-rotate", "*-*-* 00:40:00")

with subtest("only scheduled pipeline stages have timers, without catch-up or jitter"):
    assert_timer(client, "restic-backups-server", "*-*-* 01:12:00")
    assert_timer(server, "restic-client-cloud-offload", "*-*-* 01:37:00")
    assert_timer(server, "restic-client-cloud-prune", "Sun *-*-* 03:23:00")
    client.fail("systemctl cat prepare-backup-test.timer")
    server.fail("systemctl cat restic-cloud-usage-export.timer")

with subtest("incoming transfers hold maintenance across SFTP reconnects"):
    server.succeed("/etc/check-backups")
    client.succeed(
        "mkfifo /run/transfer-gate",
        "printf '%s\\n' 'pwd' '!: > /run/connected' "
        "'!read -r done < /run/transfer-gate' > /run/batch",
        "systemd-run --unit=transfer sftp -b /run/batch restic-client@restic-backup-server",
    )
    client.wait_until_succeeds("test -e /run/connected", timeout=30)
    assert_busy(server)
    client.succeed("echo done > /run/transfer-gate", timeout=10)
    client.wait_until_succeeds("systemctl show transfer -p ActiveState --value | grep -x inactive")
    assert_busy(server)
    client.succeed("sftp -b /dev/null restic-client@restic-backup-server")
    assert_busy(server)
    server.wait_until_succeeds("/etc/check-backups", timeout=30)

with subtest("running preparation and queued snapshot both hold maintenance"):
    run_guarded(client, "backup", "restic-backups-server.service", "prepare-backup-test.service")
    assert client.succeed("cat /var/lib/backup-test/preparation-count").strip() == "1"
    assert snapshot_count() == 1
    assert_metric(
        client,
        "prepare-backup-test",
        "host_observability_backup_last_success",
        "1.0",
    )
    assert_metric(
        client,
        "restic-server",
        "host_observability_backup_last_success",
        "1.0",
    )

with subtest("server offloads the repository"):
    server.wait_until_succeeds("/etc/check-backups", timeout=30)
    run_guarded(server, "offload-client", "restic-client-cloud-offload.service")
    assert cloud_snapshot_count() == 1
    metrics = assert_metric(
        server,
        "restic-client-cloud-offload",
        "host_observability_backup_last_success",
        "1.0",
    )
    assert 'backup_job="restic-client-cloud-offload"' in metrics

with subtest("server prunes the cloud repository separately"):
    run_guarded(server, "prune-client", "restic-client-cloud-prune.service")

with subtest("snapshot restores the prepared content"):
    client.succeed("rm -rf /tmp/restore")
    client.succeed("restic-server restore latest --target /tmp/restore")
    restored = client.succeed("cat /tmp/restore/var/lib/backup-test/staged/source.txt")
    assert restored.strip() == "first version", restored
    client.succeed(f"cmp {archive} /tmp/restore{archive}")

with subtest("a missing source fails the job even when prepared data is available"):
    client.succeed("rmdir /var/lib/backup-test/archives")
    client.fail("systemctl start restic-backups-server.service")
    client.succeed("/etc/check-backups")
    assert snapshot_count() == 1
    assert_metric(
        client,
        "restic-server",
        "host_observability_backup_last_success",
        "0.0",
    )
    client.succeed("mkdir /var/lib/backup-test/archives")

with subtest("failed preparation blocks a new snapshot"):
    client.succeed("touch /run/fail-backup-preparation")
    client.fail("systemctl start restic-backups-server.service")
    client.succeed("/etc/check-backups")
    client.wait_until_fails("test -e /run/backup-timing-backup/timing.prom", timeout=10)
    assert snapshot_count() == 1
    assert_metric(
        client,
        "prepare-backup-test",
        "host_observability_backup_last_success",
        "0.0",
    )

with subtest("SFTP account cannot execute commands"):
    client.fail("ssh -n restic-client@restic-backup-server true")

with subtest("The local Restic user can back up a root-staged PostgreSQL dump"):
    server.wait_for_unit("postgresql.target")
    server.succeed(
        "runuser -u postgres -- psql -d attic -c 'CREATE TABLE sample AS SELECT 42 AS value'",
        "systemctl start restic-backups-server.service",
    )
    dump = "/var/lib/attic-backup/latest/attic.dump"
    server.fail(f"runuser -u restic-cloud -- test -w {dump}")
    server.fail(f"runuser -u restic-client-offload -- test -r {dump}")
    server.succeed(
        "restic-server restore latest --target /tmp/restore",
        f"runuser -u postgres -- pg_restore -d postgres < /tmp/restore{dump}",
    )
    value = server.succeed("runuser -u postgres -- psql -At -c 'SELECT value FROM sample'")
    assert value.strip() == "42", value
