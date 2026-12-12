{
  pkgs,
  ...
}:
let
  inherit (pkgs) lib;
  inherit (import "${pkgs.path}/nixos/tests/ssh-keys.nix" pkgs)
    snakeOilPrivateKey
    snakeOilPublicKey
    ;
  GiB = 1024 * 1024 * 1024;
in
pkgs.testers.runNixOSTest {
  name = "nix-ssh-gc-deadlock";

  defaults = {
    nix.package = pkgs.nix;
    networking.firewall.enable = false;
  };

  nodes.machine = {
    virtualisation.useNixStoreImage = true;
    virtualisation.writableStore = true;
    virtualisation.additionalPaths = [
      pkgs.bash
      pkgs.coreutils
      snakeOilPrivateKey
    ];
    environment.systemPackages = [
      pkgs.coreutils
      pkgs.openssh
      pkgs.procps
      pkgs.util-linux
    ];
    nix.settings = {
      experimental-features = [ "nix-command" ];
      max-free = 0;
      min-free = 0;
      substituters = lib.mkForce [ ];
    };
  };

  nodes.builder = {
    # Auto-GC and explicit deletion must operate on an isolated, writable store.
    virtualisation.useNixStoreImage = true;
    virtualisation.writableStore = true;
    virtualisation.additionalPaths = [
      pkgs.bash
      pkgs.coreutils
    ];
    environment.systemPackages = [
      pkgs.coreutils
      pkgs.openssh
      pkgs.procps
      pkgs.util-linux
    ];
    nix.settings = {
      experimental-features = [ "nix-command" ];
      max-free = 2 * GiB;
      min-free = 1 * GiB;
      min-free-check-interval = 0;
      substituters = lib.mkForce [ ];
    };
    nix.sshServe = {
      enable = true;
      protocol = "ssh-ng";
      # Trust only lets the test upload unsigned payloads. Authentication is
      # orthogonal to the stdio forwarding path exercised here.
      trusted = true;
      keys = [ snakeOilPublicKey ];
    };
    # Let the test decide when the daemon sees low free space.
    systemd.services.nix-daemon.environment._NIX_TEST_FREE_SPACE_FILE = "/run/free-space";
    systemd.tmpfiles.rules = [
      "f /run/free-space 0644 root root - 1099511627776"
    ];
  };

  testScript = ''
    import shlex

    start_all()
    machine.wait_for_unit("multi-user.target")
    machine.wait_for_unit("nix-daemon.socket")
    builder.wait_for_unit("multi-user.target")
    builder.wait_for_unit("nix-daemon.socket")
    builder.wait_for_unit("sshd.service")
    machine.succeed("install -Dm600 ${snakeOilPrivateKey} /root/.ssh/id_ecdsa")

    # Create the payloads at runtime so the builder cannot already have them
    # from the test closure.
    payloads = []
    for name in ["first", "second"]:
        machine.succeed(f"mkdir -p /tmp/{name}")
        machine.succeed(
            f"dd if=/dev/zero of=/tmp/{name}/data-{name} bs=1048576 count=8"
        )
        payloads.append(
            machine.succeed(
                f"nix-store --store local --option min-free 0 --option max-free 0 "
                f"--add /tmp/{name}/data-{name}"
            ).strip()
        )

    # Deletion logs must exceed the forwarding proxy's socket buffer. Otherwise
    # the daemon can finish GC before the proxy stops draining its log messages.
    builder.succeed("mkdir -p /tmp/garbage")
    builder.succeed("for i in $(seq 1 6000); do echo $i > /tmp/garbage/$i; done")
    builder.succeed(
        "nix-store --store local --option min-free 0 --option max-free 0 "
        "--add /tmp/garbage/* > /run/garbage-paths"
    )
    builder.succeed("flock -n /nix/var/nix/gc.lock true")

    # Arm auto-GC only after the garbage exists. The first uploaded path is read
    # completely, then auto-GC starts while the client is still sending the
    # second path through the same ssh-ng connection.
    builder.succeed("echo 1048576 > /run/free-space")

    sshOptions = (
        "-oBatchMode=yes -oConnectTimeout=10 "
        "-oUserKnownHostsFile=/dev/null -oStrictHostKeyChecking=no"
    )
    copy = (
        "timeout --kill-after=5 120 "
        "nix copy -v --no-check-sigs --to ssh-ng://nix-ssh@builder "
        + " ".join(shlex.quote(path) for path in payloads)
    )

    with subtest("ssh-ng uploads finish while auto-GC deletes garbage"):
        try:
            machine.succeed(
                f"env NIX_SSHOPTS={shlex.quote(sshOptions)} {copy} > /run/copy.log 2>&1"
            )
            # The copied paths must be valid and the GC lock must be released.
            for path in payloads:
                builder.succeed(f"nix-store --check-validity {shlex.quote(path)}")
            builder.succeed("flock -n /nix/var/nix/gc.lock true")
            # The successful copy must have run the armed auto-GC.
            builder.fail("test -e $(head -n1 /run/garbage-paths)")
        except Exception:
            print(machine.succeed("cat /run/copy.log"))
            print(machine.succeed("ps -eLo pid,ppid,tid,wchan:32,args; lslocks"))
            print(builder.succeed("ps -eLo pid,ppid,tid,wchan:32,args; lslocks"))
            raise
  '';
}
