# ruff: noqa: F821
# The NixOS test driver provides machine and subtest.

import shlex

psql = "runuser -u atticd -- psql -XqAt -v ON_ERROR_STOP=1 -d atticd"
storage = "/var/lib/atticd/storage"


def sql(statement):
    return machine.succeed(f"{psql} -c {shlex.quote(statement)}").strip()


def check_index():
    # Match the indexed column, so a differently named upstream duplicate fails.
    indexes = sql("""
        SELECT i.indexrelid::regclass FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = i.indkey[0]
        JOIN pg_class c ON c.oid = i.indexrelid
        JOIN pg_am am ON am.oid = c.relam
        WHERE i.indrelid = 'object'::regclass AND a.attname = 'nar_id'
          AND am.amname = 'btree' AND i.indisvalid AND i.indisready AND i.indpred IS NULL
    """)
    assert len(indexes.splitlines()) == 1, indexes


def check_cache():
    machine.wait_for_open_port(8082)
    machine.wait_until_succeeds(f"test ! -e {storage}/g/go/gone", timeout=30)
    assert sql("SELECT count(*) FROM object") == "1"
    assert sql("SELECT count(*) FROM nar") == "1"
    assert sql("SELECT count(*) FROM chunk") == "1"
    url = "http://127.0.0.1:8082/test/nar/" + "1" * 32 + ".nar"
    assert machine.succeed(f"curl -fsS {url}") == "keep"
    check_index()


machine.start()
machine.wait_for_unit("postgresql.target")

with subtest("first deployment installs the index and permits rollback"):
    machine.succeed(f"{psql} -f /etc/baseline.sql")
    machine.succeed("systemctl start atticd")
    machine.wait_for_open_port(8082)
    check_index()
    machine.succeed("systemctl stop atticd", "systemctl start atticd-stock")

with subtest("upgrade a cache that already has the local index"):
    # Restore the frozen schema so future migrations encounter the index on
    # their first run, even after nixpkgs moves beyond the original release.
    sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    machine.succeed(f"{psql} -f /etc/baseline.sql", f"{psql} -f /etc/entries.sql")
    sql('CREATE INDEX "idx-object-nar-id" ON object (nar_id)')
    for name in ("keep", "gone"):
        directory = f"{storage}/{name[0]}/{name[:2]}"
        machine.succeed(f"install -d -o atticd -g atticd {directory}")
        machine.succeed(f"printf %s {name} > {directory}/{name}")
    machine.succeed("systemctl start atticd")
    check_cache()

with subtest("restart preserves the remaining entry"):
    machine.succeed("systemctl restart atticd")
    check_cache()
