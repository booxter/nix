{ pkgs, ... }:
let
  inherit (pkgs) lib;
in
pkgs.testers.runNixOSTest {
  name = "attic";

  containers.machine =
    { config, ... }:
    let
      inherit (config.services.atticd) environmentFile settings;
      serverConfig = (pkgs.formats.toml { }).generate "attic.toml" settings;
    in
    {
      services.postgresql = {
        enable = true;
        package = pkgs.postgresql_17;
        ensureDatabases = [ "atticd" ];
        ensureUsers = [
          {
            name = "atticd";
            ensureDBOwnership = true;
          }
        ];
      };

      users.groups.atticd = { };
      users.users.atticd = {
        isSystemUser = true;
        group = "atticd";
      };

      services.atticd = {
        enable = true;
        package = pkgs.attic-server-indexed;
        environmentFile = pkgs.writeText "atticd-test.env" ''
          ATTIC_SERVER_TOKEN_HS256_SECRET_BASE64=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
        '';
        settings = {
          database.url = "postgresql://atticd@localhost/atticd?host=/run/postgresql";
          listen = "127.0.0.1:8082";
          garbage-collection = {
            interval = "12 hours";
            default-retention-period = "1 month";
          };
        };
      };

      systemd.services.atticd = {
        wantedBy = lib.mkForce [ ];
        serviceConfig.DynamicUser = lib.mkForce false;
      };

      # Stock Attic refuses to migrate a database with unknown migration IDs.
      systemd.services.atticd-stock.serviceConfig = {
        Type = "oneshot";
        User = "atticd";
        EnvironmentFile = environmentFile;
        ExecStart = "${lib.getExe pkgs.attic-server} -f ${serverConfig} --mode db-migrations";
      };

      environment.systemPackages = [ pkgs.curl ];
      environment.etc."baseline.sql".source = ./attic/baseline.sql;
      environment.etc."entries.sql".source = ./attic/entries.sql;
    };

  testScript = builtins.readFile ./attic/test.py;
}
