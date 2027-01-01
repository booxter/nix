{
  config,
  lib,
  pkgs,
  ...
}:
{
  host.attic.ci.enable = true;

  services.github-runners.mmini-ci = {
    enable = true;
    url = "https://github.com/booxter/nix";
    tokenFile = config.sops.secrets."github/actions_runner/token".path;
    name = "mmini-ci";
    ephemeral = true;
    extraLabels = [ "nix-ci-darwin" ];
    noDefaultLabels = true;
    replace = true;
    extraEnvironment.CI_ATTIC_CONFIG = config.sops.templates."attic-ci.toml".path;
    serviceOverrides = {
      # Restart after deleted-registration errors so ephemeral startup registers again.
      KeepAlive = lib.mkForce true;
    };
    extraPackages = with pkgs; [
      findutils
      gawk
      gnumake
      gnugrep
      jq
    ];
  };

  host.launchd.logging.locations.github-runner = {
    directory = "/var/log/github-runners/mmini-ci";
    collect = true;
    scope = "system";
  };

  sops.secrets."github/actions_runner/token" = {
    mode = "0400";
    owner = "_github-runner";
  };
}
