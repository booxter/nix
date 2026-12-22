{
  backupTopology,
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  model = import ./client/model.nix { inherit backupTopology config lib; };
  package = pkgs.callPackage ./pkgs/backup-artifact-tools { };
  databaseSources = builtins.filter (source: source.database != null) model.sourceEntries;
  reader = model.destination.user or "root";

  # The offload accounts share a group. Grant only the local Restic user
  # access to the published files, which are replaced on every capture.
  grantReadAccess =
    directory:
    let
      setfacl = lib.getExe' pkgs.acl "setfacl";
    in
    lib.optionals (reader != "root") [
      (utils.escapeSystemdExecArgs [
        setfacl
        "-m"
        "u:${reader}:x"
        (builtins.dirOf directory)
      ])
      (utils.escapeSystemdExecArgs [
        setfacl
        "-R"
        "-P"
        "-m"
        "u:${reader}:rX"
        directory
      ])
    ];

  artifactCommand =
    artifactConfig:
    utils.escapeSystemdExecArgs [
      (lib.getExe package)
      "--config"
      artifactConfig
    ];

  mkArtifactService = source: kind: artifactConfig: extraUnitConfig: {
    description = "Create a consistent ${source.title} ${kind} backup artifact";
    restartIfChanged = false;
    stopIfChanged = false;
    unitConfig = lib.mkMerge [
      {
        RequiresMountsFor = [ source.database.stagingDir ] ++ source.database.requiresMountsFor;
      }
      extraUnitConfig
    ];
    serviceConfig = {
      Type = "oneshot";
      User = "root";
      Group = "root";
      ExecStart = artifactCommand artifactConfig;
      ExecStartPost = grantReadAccess source.database.stagingDir;
    };
  };

  mkEntry =
    source:
    let
      inherit (source) database;
      databaseName = if database.type == "sqlite" then source.name else database.name;
      service = "${databaseName}-backup";
      artifactConfig = (pkgs.formats.json { }).generate "${service}.json" (
        {
          kind = database.type;
          destinationDir = database.stagingDir;
        }
        // lib.optionalAttrs (database.type == "sqlite") {
          databasePath = database.path;
          extraCopies = map (copy: { inherit (copy) mode optional source; }) database.extraCopies;
        }
        // lib.optionalAttrs (database.type != "sqlite") {
          database = database.name;
          executable =
            if database.type == "postgresql" then
              lib.getExe' pkgs.postgresql "pg_dump"
            else
              lib.getExe' pkgs.mariadb "mariadb-dump";
        }
      );
      extraUnitConfig =
        if database.type == "postgresql" then
          { After = [ "postgresql.service" ]; }
        else if database.type == "mariadb" then
          {
            After = [ "mysql.service" ] ++ database.after;
            Requires = [ "mysql.service" ] ++ database.requires;
          }
        else
          lib.optionalAttrs (database.conditionPathExists != null) {
            ConditionPathExists = database.conditionPathExists;
          };
      kind =
        {
          sqlite = "SQLite";
          postgresql = "PostgreSQL";
          mariadb = "MariaDB";
        }
        .${database.type};
    in
    {
      name = service;
      value = mkArtifactService source kind artifactConfig extraUnitConfig;
    };
in
{
  config = lib.mkIf (databaseSources != [ ]) {
    systemd.services = builtins.listToAttrs (map mkEntry databaseSources);
  };
}
