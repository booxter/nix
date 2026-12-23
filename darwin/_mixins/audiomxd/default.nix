{ lib, pkgs, ... }:
let
  supervisor = pkgs.callPackage ./pkgs/audiomxd-limit {
    cpulimit = pkgs.callPackage ./pkgs/cpulimit { };
  };
  log = "/var/log/nix-darwin/audiomxd-limit.log";
in
{
  # With no console user, Bluetooth routing can retry continuously, burning
  # more than a core across audiomxd and configd. Limiting audiomxd alone
  # relieves both. Recheck at the login window after macOS updates.
  # Reproduced on 27.3 and 27.3.1. See also:
  # https://developer.apple.com/forums/thread/865453
  # https://github.com/Cosmo/pectin/issues/21
  # https://diffio.ai/blog/unattended-mac-mini-fleet-setup/
  launchd.daemons.audiomxd-limit = {
    command = lib.getExe supervisor;
    serviceConfig = {
      # Background timer coalescing can stretch the limiter's sleep intervals.
      ProcessType = "Standard";
      RunAtLoad = true;
      KeepAlive.SuccessfulExit = false;
      ThrottleInterval = 2;
      StandardOutPath = log;
      StandardErrorPath = log;
    };
  };
}
