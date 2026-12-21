{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "nix-auto-gc";

  nodes.machine = {
    # Run real garbage collection against an isolated, writable store.
    virtualisation.useNixStoreImage = true;
    virtualisation.writableStore = true;
    nix.package = pkgs.nix;
    nix.settings = {
      min-free = 1024;
      max-free = 2048;
      min-free-check-interval = 0;
    };
    systemd.services.nix-daemon.environment = {
      _NIX_TEST_FREE_SPACE_FILE = "/run/free-space";
      _NIX_TEST_GC_SYNC_2 = "/run/gc-sync";
    };
  };

  testScript = ''
    import datetime

    machine.start()
    machine.wait_for_unit("nix-daemon.socket")
    # Stay below min-free even after the first collection.
    machine.succeed("echo 100 > /run/free-space; mkfifo /run/gc-sync")

    def add(name: str) -> None:
        machine.succeed(f"echo {name} > /run/{name}")
        machine.succeed(
            f"(nix-store --store daemon --add /run/{name}; echo $? > /run/{name}.status) "
            f"> /run/{name}.log 2>&1 &"
        )

    def wait_for(name: str, message: str) -> None:
        machine.wait_until_succeeds(
            f"grep -F '{message}' /run/{name}.log || test -e /run/{name}.status",
            timeout=datetime.timedelta(seconds=30),
        )
        log = machine.succeed(f"cat /run/{name}.log")
        assert message in log, log

    scan = "finding garbage collector roots"
    add("first")
    wait_for("first", scan)
    add("second")
    wait_for("second", "waiting for")

    # Release the first collector and let any redundant passes run to completion.
    machine.succeed("exec 3>/run/gc-sync; unlink /run/gc-sync; touch /run/gc-sync; exec 3>&-")
    for name in ["first", "second"]:
        machine.wait_until_succeeds(f"test -s /run/{name}.status")
        machine.succeed(f"cat /run/{name}.log; grep -qx 0 /run/{name}.status")

    logs = machine.succeed("cat /run/first.log /run/second.log")
    scans = logs.count(scan)
    assert scans == 1, f"Expected one GC root scan, got {scans}\n{logs}"

    # Each import gets a fresh daemon worker. A skipped collection must
    # leave the baseline at 100 so the cumulative drop to 97 triggers GC.
    def import_at(free: int) -> str:
        return machine.succeed(
            f"echo {free} > /run/free-space; echo {free} > /run/input-{free}; "
            f"nix-store --store daemon --add /run/input-{free}"
        ).strip()

    path = import_at(100)
    import_at(98)
    machine.succeed(f"test -e {path}")
    import_at(97)
    machine.fail(f"test -e {path}")
  '';
}
