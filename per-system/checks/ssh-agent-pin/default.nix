{ pkgs }:
let
  python = pkgs.python3.withPackages (ps: [ ps.pydantic ]);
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

    rm connected touched prompts device-events
    if ssh-add -T key.pub; then
      echo "Signed with the requested key unplugged" >&2
      exit 1
    fi
    test ! -e prompts
    test ! -e device-events
    touch "$out"
  ''
