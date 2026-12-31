{
  config,
  lib,
  pkgs,
  ...
}:
let
  username = config.host.username;
  home = config.users.users.${username}.home;
  logDirectory = "/var/log/codex-remote";
  logFile = "${logDirectory}/server.log";
in
{
  launchd.daemons.codex-remote = {
    # Retry until SOPS has rendered the MCP credentials. Use the default
    # control socket so 'codex remote-control pair' reaches this process.
    command = lib.escapeShellArgs [
      "/bin/sh"
      "-c"
      ''
        if ! test -r /etc/codex/config.toml || ! test -r "$HOME/.codex/.env"; then
          echo "Waiting for Codex configuration and MCP credentials" >&2
          exit 1
        fi

        exec ${lib.getExe pkgs.codex} app-server --listen unix:// --remote-control
      ''
    ];

    serviceConfig = {
      UserName = username;
      WorkingDirectory = home;
      EnvironmentVariables = {
        HOME = home;
        PATH = "/etc/profiles/per-user/${username}/bin:/run/current-system/sw/bin:/nix/var/nix/profiles/default/bin:/usr/bin:/bin:/usr/sbin:/sbin";
      };
      KeepAlive = true;
      ThrottleInterval = 30;
      StandardOutPath = logFile;
      StandardErrorPath = logFile;
    };
  };

  host.launchd.logging.locations.codex-remote = {
    directory = logDirectory;
    collect = false;
    scope = "system";
  };

  system.tmpfiles.settings.codex-remote.${logDirectory}.d = {
    user = username;
    group = "staff";
    mode = "0700";
  };
}
