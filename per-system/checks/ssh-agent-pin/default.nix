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
  openssh = testPkgs.openssh-yubikey.overrideAttrs (old: {
    pname = "openssh-test-security-key";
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
          rm -f connected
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
    if ssh-add -T key.pub; then
      echo "Signed after PIN cancellation" >&2
      exit 1
    fi
    diff -u <(echo pin) prompts
    test ! -e device-events

    rm connected cancel prompts
    if ssh-add -T key.pub; then
      echo "Signed with the requested key unplugged" >&2
      exit 1
    fi
    test ! -e prompts
    test ! -e device-events

    # Removing the key during PIN entry must stop the signing operation.
    touch connected unplug
    if timeout 10 ssh-add -T key.pub; then
      echo "Signed after the requested key was removed during PIN entry" >&2
      exit 1
    fi
    grep -qx pin prompts
    test ! -e device-events
    rm unplug prompts

    # An unmarked key can still request a PIN during ordinary OpenSSH signing.
    touch connected
    jq '.[0].pin_first = false' identities.json > ordinary.json
    mv ordinary.json identities.json
    timeout 10 ssh-add -T key.pub
    diff -u <(printf 'pin\ntouch\n') <(tail -n 2 prompts)
    touch "$out"
  ''
