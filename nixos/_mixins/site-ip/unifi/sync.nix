{
  pkgs,
  systemd,
  environment,
  executable,
}:
let
  # The executable derives firewall rules from the inventory.
  hash = builtins.hashString "sha256" (builtins.toJSON { inherit environment executable; });
  systemctl = "${systemd}/bin/systemctl";
in
{
  # Keep the hash in the running script. A reload can change the unit
  # (including any ExecStartPost command) while the sync is in progress.
  serviceConfig.StateDirectory = "unifi-sync";
  serviceConfig.ExecStart = pkgs.writeShellScript "unifi-sync" ''
    set -eu
    ${executable}

    stamp="$STATE_DIRECTORY/last-applied-payload"
    printf '%s\n' ${hash} > "$stamp.tmp"
    ${pkgs.coreutils}/bin/mv -f "$stamp.tmp" "$stamp"
  '';

  activate = pkgs.writeShellScript "unifi-sync-activate" ''
    set -eu
    if [ "''${NIXOS_ACTION:-}" = dry-activate ] || [ ! -d /run/systemd/system ]; then
      exit 0
    fi

    applied() {
      local stamp=/var/lib/unifi-sync/last-applied-payload
      [[ -r "$stamp" && "$(<"$stamp")" = ${hash} ]]
    }

    if applied; then
      exit 0
    fi

    ${systemctl} daemon-reload
    # The first start may join a timer job using the pre-reload payload.
    for attempt in 1 2; do
      ${systemctl} start unifi-sync.service
      if applied; then
        exit 0
      fi
    done

    echo "UniFi sync did not apply the requested configuration" >&2
    exit 1
  '';
}
