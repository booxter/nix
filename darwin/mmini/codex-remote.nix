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
      envFile = config.sops.templates."codex-${username}.env".path or null;
      logDirectory = "/var/log/${name}";
    }
  ) users;

  daemon =
    _:
    {
      username,
      home,
      envFile,
      logDirectory,
    }:
    let
      logFile = "${logDirectory}/server.log";
      requiredFiles = [
        "/etc/codex/config.toml"
      ]
      ++ lib.optional (envFile != null) "${home}/.codex/.env";
    in
    {
      # Retry until SOPS has rendered the MCP credentials. Use the default
      # control socket so 'codex remote-control pair' reaches this process.
      command = lib.escapeShellArgs [
        "/bin/sh"
        "-c"
        ''
          for file in ${lib.escapeShellArgs requiredFiles}; do
            if ! test -r "$file"; then
              echo "Waiting for $file" >&2
              exit 1
            fi
          done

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

  envJobs = lib.filterAttrs (_: job: job.envFile != null) jobs;
  checksum = job: "${pkgs.coreutils}/bin/sha256sum ${lib.escapeShellArg job.envFile}";
in
{
  launchd.daemons = lib.mapAttrs daemon jobs;

  # Codex reads .env only at startup. Capture it before launchd can run
  # sops-install-secrets and compare after sops-nix's postActivation hook.
  system.activationScripts.preActivation.text = lib.concatMapAttrsStringSep "\n" (_: job: ''
    codexEnv_${job.username}=
    if [[ -f ${lib.escapeShellArg job.envFile} ]]; then
      codexEnv_${job.username}=$(${checksum job})
    fi
  '') envJobs;

  system.activationScripts.postActivation.text = lib.mkOrder 1600 (
    lib.concatMapAttrsStringSep "\n" (name: job: ''
      currentCodexEnv=$(${checksum job})
      if [[ "$codexEnv_${job.username}" != "$currentCodexEnv" ]]; then
        /bin/launchctl kickstart -k system/${config.launchd.labelPrefix}.${name}
      fi
    '') envJobs
  );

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
