{ pkgs, ups }:
pkgs.writeShellApplication {
  name = "install-upsmon-config";
  runtimeInputs = [
    pkgs.coreutils
    pkgs.diffutils
    pkgs.gnused
  ];
  text = ''
    passwordFile=$1
    target=$2
    shift 2

    # NUT 2.8.5 treats even a quoted hash as a comment unless escaped.
    password=$(sed 's/[\\"#]/\\&/g' "$passwordFile")
    if [[ -z "$password" || "$password" == *$'\n'* || "$password" == *$'\r'* ]]; then
      echo "Expected a single nonempty UPS password" >&2
      exit 1
    fi

    tmp=$(mktemp "$target.XXXXXX")
    trap 'rm -f "$tmp"' EXIT
    cat > "$tmp" <<EOF
    MINSUPPLIES 1
    MONITOR ${ups} 1 upsslave "$password" slave
    NOTIFYCMD ${pkgs.nut}/bin/upssched
    NOTIFYFLAG ONBATT SYSLOG+EXEC
    NOTIFYFLAG ONLINE SYSLOG+EXEC
    NOTIFYFLAG LOWBATT SYSLOG+EXEC
    POWERDOWNFLAG /var/lib/nut/upsmon.powerdown
    RUN_AS_USER root
    SHUTDOWNCMD /sbin/shutdown -h now
    EOF

    if ! cmp -s "$tmp" "$target"; then
      chmod 0400 "$tmp"
      mv -f "$tmp" "$target"
      # Activation passes a restart command. At boot the monitor starts next.
      "$@"
    fi
  '';
}
