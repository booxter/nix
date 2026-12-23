{
  backupTopology,
  config,
  lib,
  pkgs,
  ...
}:
let
  model = import ./model.nix { inherit backupTopology config lib; };
  inherit (model) job;
  resticServiceName = "restic-backups-${if job == null then "unused" else job.name}";
  sshHostAlias = "restic-backup-${if job == null then "unused" else job.name}";
  preparationUnits = map (preparation: "${preparation.service}.service") (
    builtins.attrValues (if job == null then { } else job.preparations)
  );
in
{
  config = lib.mkIf (job != null) {
    environment.systemPackages = [ pkgs.restic ];

    host.maintenance.guardedUnits = [ "${resticServiceName}.service" ] ++ preparationUnits;

    host.maintenance.jobs.backup = {
      window = "overnight";
      # Reserve the whole chain, from the first preparation through local pruning.
      durationMinutes = lib.mkDefault 10;
      resources.hosts.${job.destination.server} = "shared";
    };

    services.restic.backups.${job.name} = {
      inherit (job) exclude paths;
      initialize = true;
      passwordFile = job.destination.passwordFile;
      repository =
        if job.destination.transport == "local" then
          job.destination.repositoryPath
        else
          "sftp:${job.destination.ingestUser}@${sshHostAlias}:${job.destination.repositoryPath}";
      pruneOpts = [
        "--keep-daily 7"
        "--keep-weekly 8"
        "--keep-monthly 6"
      ];
      runCheck = false;
      # Missed runs wait for the next reservation instead of catching up during maintenance.
      timerConfig.OnCalendar = config.host.maintenance.schedules.backup.start;
      user = job.destination.user;
    };

    programs.ssh.extraConfig = lib.mkIf (job.destination.transport == "sftp") (
      lib.mkAfter ''
        Host ${sshHostAlias}
          HostName ${job.destination.server}
          HostKeyAlias ${job.destination.server}
          IdentityFile ${job.destination.identityFile}
          IdentitiesOnly yes
          BatchMode yes
      ''
    );

    systemd.services.${resticServiceName} = {
      wants = job.destination.dependencyUnits;
      after = job.destination.dependencyUnits ++ preparationUnits;
      requires = preparationUnits;
      # Restic skips unmatched --files-from entries even when the snapshot succeeds.
      preStart = lib.mkBefore ''
        ${pkgs.coreutils}/bin/stat -L -- ${lib.escapeShellArgs job.requiredPaths} > /dev/null
      '';
      unitConfig.RequiresMountsFor =
        job.requiredPaths
        ++ lib.optional (job.destination.transport == "local") job.destination.repositoryPath;
    };
  };
}
