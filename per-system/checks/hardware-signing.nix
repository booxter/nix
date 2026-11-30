{ pkgs }:
let
  openssh = pkgs.openssh-yubikey;
  fixtures = pkgs.runCommand "hardware-signing-fixtures" { nativeBuildInputs = [ openssh ]; } ''
    mkdir -p "$out"
    for name in local forwarded unapproved; do
      ssh-keygen -q -t ed25519 -N "" -C "$name" -f "$out/$name"
    done
    cat "$out/local.pub" "$out/forwarded.pub" > "$out/approved"
  '';
  selectKey = pkgs.callPackage ../../hm/_mixins/ssh/pkgs/git-hardware-signing-key {
    inherit openssh;
    approvedKeysFile = "${fixtures}/approved";
    localIdentityCommand = toString (
      pkgs.writeShellScript "load-signing-key" ''
        set -eu
        ${openssh}/bin/ssh-add -q unapproved-key local-key
        cat ${fixtures}/local.pub
      ''
    );
  };
  dedicated = selectKey.override {
    localSigners = [
      {
        kind = "yubikey";
        public_key = "${fixtures}/local.pub";
        serial = "100";
        handle = "local-key";
      }
      {
        kind = "secretive";
        public_key = "${fixtures}/forwarded.pub";
        socket = "secretive.sock";
      }
    ];
    ssh-device = pkgs.writeShellScriptBin "ssh-device" ''
      set -eu
      case "$1" in
        present) exit "$DEVICE_STATUS" ;;
        load)
          ${openssh}/bin/ssh-add -q "$2"
          cat "${fixtures}/local.pub"
          ;;
      esac
    '';
  };
  routedKeygen = pkgs.writeShellScript "git-ssh-keygen" ''
    exec ${dedicated}/bin/git-hardware-signing-key --ssh-keygen "$@"
  '';
in
pkgs.runCommand "hardware-signing"
  {
    nativeBuildInputs = [
      pkgs.git
      openssh
    ];
    __darwinAllowLocalNetworking = true;
  }
  ''
    export GIT_CONFIG_NOSYSTEM=1
    export GIT_CONFIG_GLOBAL=/dev/null
    export SSH_AUTH_SOCK="$TMPDIR/agent.sock"
    eval "$(ssh-agent -a "$SSH_AUTH_SOCK")"
    trap 'ssh-agent -k >/dev/null' EXIT

    git init repo
    cd repo
    git config user.name Operator
    git config user.email operator@example.test
    git config gpg.format ssh
    git config commit.gpgSign true
    git config gpg.ssh.defaultKeyCommand ${selectKey}/bin/git-hardware-signing-key
    git config gpg.ssh.allowedSignersFile "$PWD/allowed-signers"
    install -m 600 ${fixtures}/local local-key
    install -m 600 ${fixtures}/forwarded forwarded-key
    install -m 600 ${fixtures}/unapproved unapproved-key
    printf 'operator@example.test %s\n' "$(cat ${fixtures}/local.pub)" > allowed-signers
    printf 'operator@example.test %s\n' "$(cat ${fixtures}/forwarded.pub)" >> allowed-signers

    # Local signing selects an approved identity among the configured handles.
    unset SSH_CONNECTION
    ssh-add forwarded-key
    git commit --allow-empty -m local
    git verify-commit HEAD
    printf 'operator@example.test %s\n' "$(cat ${fixtures}/local.pub)" > local-signers
    git -c gpg.ssh.allowedSignersFile="$PWD/local-signers" verify-commit HEAD

    # Each signature must verify against its own key. The roaming key lives
    # exclusively in a second agent, standing in for Secretive.
    ordinary_pid=$SSH_AGENT_PID
    ordinary_socket=$SSH_AUTH_SOCK
    eval "$(ssh-agent -a "$PWD/secretive.sock")"
    ssh-add forwarded-key
    secretive_pid=$SSH_AGENT_PID
    export SSH_AUTH_SOCK=$ordinary_socket
    trap 'kill "$secretive_pid" "$ordinary_pid"' EXIT
    ssh-add -d ${fixtures}/forwarded.pub
    git config gpg.ssh.defaultKeyCommand ${dedicated}/bin/git-hardware-signing-key
    git config gpg.ssh.program ${routedKeygen}
    export DEVICE_STATUS=0
    git commit --allow-empty -m docked
    git -c gpg.ssh.allowedSignersFile="$PWD/local-signers" verify-commit HEAD
    export DEVICE_STATUS=3
    git tag -s roaming -m roaming
    printf 'operator@example.test %s\n' "$(cat ${fixtures}/forwarded.pub)" > roaming-signers
    git -c gpg.ssh.allowedSignersFile="$PWD/roaming-signers" verify-tag roaming
    export DEVICE_STATUS=1
    if git commit --allow-empty -m unreadable-device; then
      exit 1
    fi

    # Remote signing uses the originating key, even with other agent identities.
    ssh-add -D
    ssh-add unapproved-key forwarded-key
    export SSH_CONNECTION='client 1234 server 22'
    git commit --allow-empty -m forwarded
    printf 'operator@example.test %s\n' "$(cat ${fixtures}/forwarded.pub)" > allowed-signers
    git verify-commit HEAD

    # Neither a software-only agent nor no agent may trigger a local fallback.
    ssh-add -D
    ssh-add unapproved-key
    if git commit --allow-empty -m rejected-software; then
      echo 'Signing unexpectedly accepted an unapproved key' >&2
      exit 1
    fi
    ssh-add -D
    if git commit --allow-empty -m rejected-empty; then
      echo 'Remote signing unexpectedly loaded the local key' >&2
      exit 1
    fi
    unset SSH_AUTH_SOCK
    if git commit --allow-empty -m rejected-no-agent; then
      echo 'Signing unexpectedly succeeded without an agent' >&2
      exit 1
    fi
    touch "$out"
  ''
