{
  backupTopology,
  config,
  lib,
}:
let
  hostName = config.networking.hostName;
  cfg = config.host.backups;
in
rec {
  inherit cfg hostName;

  sources = lib.filterAttrs (_: source: source.enable) cfg.sources;
  sourceEntries = lib.mapAttrsToList (name: source: source // { inherit name; }) sources;
  destination =
    if cfg.destination != null && backupTopology.client.destination != null then
      cfg.destination
      // backupTopology.client.destination
      // {
        passwordFile =
          backupTopology.client.destination.passwordFile
            or config.sops.secrets.${passwordSecretFor backupTopology.client.destination}.path;
        identityFile =
          if backupTopology.client.destination.transport == "sftp" then
            backupTopology.client.destination.identityFile or config.sops.secrets.${sshKeySecret}.path
          else
            null;
        dependencyUnits =
          backupTopology.client.destination.dependencyUnits or [ "sops-install-secrets.service" ];
      }
    else
      null;

  jobName = destination.server;

  passwordSecretFor =
    destination:
    if destination.transport == "local" then
      "backup/restic/${hostName}/cloud/localPassword"
    else
      "backup/restic/local/password";
  sshKeySecret = "backup/restic/local/ssh/privateKey";

  pathsFor =
    source:
    source.paths
    ++ lib.optionals (source.preparation != null) source.preparation.paths
    ++ lib.optional (source.database != null) source.database.stagingDir;
  requiredPaths = lib.unique (lib.concatMap pathsFor sourceEntries);

  # Restic only needs the roots, but a missing nested source must still fail the job.
  pathCovers = root: path: path == root || lib.hasPrefix "${lib.removeSuffix "/" root}/" path;
  rootPaths = builtins.filter (
    path: !builtins.any (root: root != path && pathCovers root path) requiredPaths
  ) requiredPaths;
  excludesFor = selectedSources: lib.unique (lib.concatMap (source: source.exclude) selectedSources);

  preparationFor =
    source:
    if source.preparation != null then
      {
        name = source.preparation.service;
        value = {
          service = source.preparation.service;
          title = "${source.title} Capture";
        };
      }
    else if source.database != null then
      let
        inherit (source) database;
        serviceName = "${if database.type == "sqlite" then source.name else database.name}-backup";
      in
      {
        name = serviceName;
        value = {
          service = serviceName;
          title = "Create a consistent ${source.title} ${
            {
              sqlite = "SQLite";
              postgresql = "PostgreSQL";
              mariadb = "MariaDB";
            }
            .${database.type}
          } backup artifact";
        };
      }
    else
      null;
  preparations = builtins.listToAttrs (
    builtins.filter (entry: entry != null) (map preparationFor sourceEntries)
  );

  job =
    if sources == { } || destination == null then
      null
    else
      {
        name = jobName;
        title =
          if destination.transport == "local" then
            "${lib.strings.toSentenceCase hostName} Local Restic"
          else
            "Restic To ${lib.strings.toSentenceCase destination.server}";
        paths = rootPaths;
        exclude = excludesFor sourceEntries;
        inherit destination preparations requiredPaths;
      };
}
