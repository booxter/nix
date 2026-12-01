{ pkgs }:
let
  python = pkgs.python3.withPackages (ps: [ ps.msgspec ]);
  resolver = pkgs.writeShellScriptBin "ssh-device" ''
    export PYTHONPATH=${pkgs.ssh-device}/${pkgs.python3.sitePackages}
    exec ${python}/bin/python ${./resolver.py} "$@"
  '';
  # Exercise the internal provider path, where the agent applies PIN policy.
  # External SK providers deliberately bypass both the policy and the resolver.
  testPkgs = pkgs.extend (_: _: { ssh-device = resolver; });
  testSocket = pkgs.writeText "test-device-socket.h" ''
    #define SSH_DEVICE_SOCKET_DIR "test-ssh"
  '';
  openssh = testPkgs.openssh-yubikey.overrideAttrs (old: {
    pname = "openssh-test-security-key";
    env = (old.env or { }) // {
      NIX_CFLAGS_COMPILE = (old.env.NIX_CFLAGS_COMPILE or "") + " -include ${testSocket}";
    };
    postPatch = (old.postPatch or "") + ''
      cp ${./security-key.c} sk-usbhid.c
    '';
  });
  askpass = pkgs.writeShellScript "test-askpass" ''
    set -eu
    case "$1" in
      "Enter PIN "*)
        echo pin >> prompts
        if test -e cancel; then
          exit 1
        fi
        if test -e unplug; then
          rm -f connected service-connected
        fi
        rm -f touched
        echo 123456
        ;;
      "Confirm user presence "*)
        echo touch >> prompts
        touch touched
        ;;
      *) echo "Unexpected prompt: $1" >> prompts; exit 1 ;;
    esac
  '';
in
pkgs.runCommand "ssh-agent-pin"
  {
    nativeBuildInputs = [
      openssh
      pkgs.jq
    ];
    __darwinAllowLocalNetworking = true;
  }
  ''
    ssh-keygen -q -t ed25519-sk -O verify-required -N "" -f key
    jq -n --rawfile key key.pub '[{serial: "100", public_key: $key, pin_first: true}]' > identities.json
    export SSH_ASKPASS=${askpass}
    export SSH_ASKPASS_REQUIRE=force
    export SSH_AUTH_SOCK="$PWD/agent.sock"
    ssh-agent -d -a "$SSH_AUTH_SOCK" 2>agent.log &
    agent=$!
    trap 'kill "$agent"' EXIT
    timeout 10 sh -c 'until test -S "$SSH_AUTH_SOCK"; do sleep 0.05; done'
    ssh-add key

    expect_signing_failure() {
      local status=0
      timeout 10 ssh-add -T key.pub || status=$?
      if [[ "$status" != 1 ]]; then
        echo "$1: expected signing failure, got exit status $status" >&2
        exit 1
      fi
    }

    touch connected
    # -T requests a signature through the agent and verifies it with key.pub.
    if ! timeout 10 ssh-add -T key.pub; then
      cat agent.log >&2
      exit 1
    fi
    diff -u <(printf 'pin\ntouch\n') prompts
    diff -u <(echo 'with PIN') device-events

    rm touched prompts device-events
    touch cancel
    expect_signing_failure "PIN canceled"
    diff -u <(echo pin) prompts
    test ! -e device-events

    rm connected cancel prompts
    expect_signing_failure "Token unplugged"
    test ! -e prompts
    test ! -e device-events

    # Removing the key during PIN entry must stop the signing operation.
    touch connected unplug
    expect_signing_failure "Token removed during PIN entry"
    grep -qx pin prompts
    test ! -e device-events
    rm unplug prompts

    # An unmarked key can still request a PIN during ordinary OpenSSH signing.
    touch connected
    jq '.[0].pin_first = false' identities.json > ordinary.json
    mv ordinary.json identities.json
    timeout 10 ssh-add -T key.pub
    diff -u <(printf 'pin\ntouch\n') <(tail -n 2 prompts)

    # Only the service can see this token. Both the PIN check and the
    # signing lookup must reach it for the signature to verify.
    mkdir -m 700 test-ssh
    jq '.[0].pin_first = true' identities.json > marked.json
    mv marked.json identities.json
    rm connected prompts device-events
    touch service-connected
    ${resolver}/bin/ssh-device serve &
    service=$!
    trap 'kill "$service" "$agent"' EXIT
    timeout 10 sh -c 'until test -S test-ssh/ssh-device-query.sock; do sleep 0.05; done'
    timeout 10 ssh-add -T key.pub
    diff -u <(printf 'pin\ntouch\n') prompts
    diff -u <(echo 'with PIN') device-events

    rm prompts device-events
    touch unplug
    expect_signing_failure "Token removed during PIN entry with service online"
    grep -qx pin prompts
    test ! -e device-events

    # The CLI sees a token, but the service reports it absent.
    touch connected
    rm unplug prompts
    expect_signing_failure "Service reports missing token"
    test ! -e prompts
    test ! -e device-events

    touch stop-service
    expect_signing_failure "Service exited during lookup"
    test ! -e prompts
    test ! -e device-events
    wait "$service"
    trap 'kill "$agent"' EXIT

    # The next independent signature can use the CLI once the socket is gone.
    timeout 10 ssh-add -T key.pub
    diff -u <(printf 'pin\ntouch\n') prompts
    touch "$out"
  ''
