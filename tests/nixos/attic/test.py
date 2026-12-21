# ruff: noqa: F821
# The NixOS test driver provides machine and subtest.

import shlex

psql = "runuser -u atticd -- psql -XqAt -v ON_ERROR_STOP=1 -d atticd"
storage = "/var/lib/atticd/storage"


def sql(statement):
    return machine.succeed(f"{psql} -c {shlex.quote(statement)}").strip()


def wait_for_chunks(count):
    query = shlex.quote("SELECT count(*) FROM chunk")
    machine.wait_until_succeeds(f"{psql} -c {query} | grep -qx {count}", timeout=30)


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

with subtest("one pass leaves excess orphan files for the next run"):
    machine.succeed("systemctl stop atticd")
    directory = f"{storage}/g/gc"
    machine.succeed(f"install -d -o atticd -g atticd {directory}")
    machine.succeed(f"cd {directory} && seq -f 'gc%.0f' 1 5001 | xargs touch")
    sql("""
        INSERT INTO chunk (state, chunk_hash, chunk_size, file_size, compression,
                           remote_file, remote_file_id, created_at)
        SELECT 'V', md5(name), 0, 0, 'none',
               json_build_object('Local', json_build_object('name', name))::text,
               'local:' || name, now()
        FROM (SELECT 'gc' || i AS name FROM generate_series(1, 5001) AS i) AS files
    """)
    machine.succeed("systemctl start atticd")
    # One live chunk and one orphan should remain after the batch commits.
    wait_for_chunks(2)
    assert machine.succeed(f"find {directory} -type f | wc -l").strip() == "1"

with subtest("restart drains the backlog and preserves the live entry"):
    machine.succeed("systemctl restart atticd")
    wait_for_chunks(1)
    assert not machine.succeed(f"find {directory} -type f")
    check_cache()
