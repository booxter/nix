{
  config,
  lib,
  ...
}:
let
  hasAttic = config.host.attic.realmServers != { };
in
{
  imports = [
    ./builder-observability.nix
    ./cache-preference.nix
    ./linux-builder.nix
    ./nixpkgs-review.nix
    ./open.nix
  ];

  nix.gc.automatic = true;
  nix.gc.interval = [
    (
      {
        Hour = 3;
        Minute = 15;
      }
      // lib.optionalAttrs (!hasAttic) { Weekday = 6; }
    )
  ];
  nix.optimise.automatic = true;
  nix.optimise.interval = [
    {
      Hour = 4;
      Minute = 15;
    }
  ];
  nix.settings.sandbox = "relaxed";

  # TODO: Contribute the FSEvents fix to the Nix installers, starting with
  # https://github.com/NixOS/nix-installer/pull/183
  system.activationScripts.postActivation.text = lib.mkAfter ''
    if [ -d /nix/store ]; then
      echo "Hiding the Nix store from macOS metadata services."
      /usr/bin/chflags hidden /nix

      if [ ! -e /nix/.metadata_never_index ]; then
        /usr/bin/install -m 0644 -o root -g wheel /dev/null /nix/.metadata_never_index
      fi

      # Once Finder sees a store symlink, live events trigger full store scans.
      # At mount time, no_log takes precedence over ignore and leaves live events enabled.
      # https://sandydoo.me/writing/2026-12-finder-on-macos-is-slowing-down-your-nix-builds/
      /usr/bin/install -d -m 0700 -o root -g wheel /nix/.fseventsd
      if [ ! -e /nix/.fseventsd/ignore ]; then
        /usr/bin/install -m 0600 -o root -g wheel /dev/null /nix/.fseventsd/ignore
      fi
      /bin/rm -f /nix/.fseventsd/no_log
    fi
  '';
}
