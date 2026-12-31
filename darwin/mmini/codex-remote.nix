{
  config,
  lib,
  pkgs,
  ...
}:
let
  users = lib.filterAttrs (_: user: user.programs.codex.enable) config.home-manager.users;
  jobs = lib.mapAttrs' (
    username: user:
    let
      name = "codex-remote" + lib.optionalString (username != config.host.username) "-${username}";
    in
    lib.nameValuePair name {
      inherit username;
      home = user.home.homeDirectory;
      logDirectory = "/var/log/${name}";
    }
  ) users;

  daemon =
    _:
    {
      username,
      home,
      logDirectory,
    }:
    let
      logFile = "${logDirectory}/server.log";
    in
    {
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
in
{
  launchd.daemons = lib.mapAttrs daemon jobs;

  host.launchd.logging.locations = lib.mapAttrs (_: job: {
    directory = job.logDirectory;
    collect = false;
    scope = "system";
  }) jobs;

  system.tmpfiles.settings.codex-remote = lib.mapAttrs' (
    _: job:
    lib.nameValuePair job.logDirectory {
      d = {
        user = job.username;
        group = "staff";
        mode = "0700";
      };
    }
  ) jobs;
}
