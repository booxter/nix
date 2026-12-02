{ pkgs }:
let
  python = pkgs.python3.withPackages (_: pkgs.ssh-device.dependencies);
  # Exercise the internal provider path, where the agent applies PIN policy.
  testSocket = pkgs.writeText "test-device-socket.h" ''
    #define SSH_DEVICE_SOCKET_DIR "test-ssh"
  '';
  openssh = pkgs.openssh-yubikey.overrideAttrs (old: {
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
          rm usb/dock
        fi
        if test -e swap; then
          ln -sfn replacement usb/dock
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

    start_service() {
      PYTHONPATH=${pkgs.ssh-device}/${pkgs.python3.sitePackages} \
        ${python}/bin/python ${./resolver.py} &
      service=$!
      trap 'kill "$service" "$agent"' EXIT
      timeout 10 sh -c 'until test -S test-ssh/ssh-device-query.sock; do sleep 0.05; done'
    }

    mkdir -m 700 test-ssh
    mkdir usb
    printf %s 100 > usb/original
    printf %s 300 > usb/replacement
    printf %s 200 > usb/other-key
    ln -s other-key usb/other
    ln -s original usb/dock
    expect_signing_failure "Service offline with token connected"
    test ! -e prompts
    test ! -e device-events

    start_service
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

    rm usb/dock cancel prompts
    expect_signing_failure "Token unplugged"
    test ! -e prompts
    test ! -e device-events

    # Removing the key during PIN entry must stop the signing operation.
    ln -s original usb/dock
    touch unplug
    expect_signing_failure "Token removed during PIN entry"
    grep -qx pin prompts
    test ! -e device-events
    rm unplug prompts

    # The OS can reuse the same device path without an intervening lookup.
    ln -s original usb/dock
    touch swap
    expect_signing_failure "Another token took the same device path during PIN entry"
    grep -qx pin prompts
    test ! -e device-events
    rm prompts swap
    expect_signing_failure "Only the replacement token is connected"
    test ! -e prompts
    test ! -e device-events

    # An unmarked key can still request a PIN during ordinary OpenSSH signing.
    ln -sfn original usb/dock
    mv identities.json marked.json
    jq '.[0].pin_first = false' marked.json > identities.json
    timeout 10 ssh-add -T key.pub
    diff -u <(printf 'pin\ntouch\n') <(tail -n 2 prompts)
    diff -u <(printf 'without PIN\nwith PIN\n') device-events

    # An unknown key uses the provider's default device and PIN retry.
    rm prompts device-events
    echo '[]' > identities.json
    touch default-device
    timeout 10 ssh-add -T key.pub
    diff -u <(printf 'without PIN\nwith PIN\n') device-events

    mv marked.json identities.json
    rm default-device prompts device-events
    touch stop-service
    expect_signing_failure "Service exited during lookup"
    test ! -e prompts
    test ! -e device-events
    wait "$service"
    trap 'kill "$agent"' EXIT

    expect_signing_failure "Service offline after exit"
    test ! -e prompts
    test ! -e device-events

    rm stop-service
    start_service
    timeout 10 ssh-add -T key.pub
    diff -u <(printf 'pin\ntouch\n') prompts
    diff -u <(echo 'with PIN') device-events
    touch "$out"
  ''
