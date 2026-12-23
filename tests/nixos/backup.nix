{ inputs, pkgs, ... }:
let
  fixtures = ./backup;
  password = "test-password";
  clientPrivateKey = pkgs.writeText "backup-test-client-key" (
    builtins.readFile (fixtures + "/client-key")
  );
  s3AccessKey = "GKaaaaaaaaaaaaaaaaaaaaaaaa";
  s3SecretKey = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
  pauseJob = ''
    while test -e /run/pause-backup; do
      sleep 0.1
    done
  '';
in
pkgs.testers.runNixOSTest {
  name = "backup";

  defaults =
    {
      config,
      lib,
      nodes,
      ...
    }:
    {
      imports = [
        inputs.sops-nix.nixosModules.sops
        ../../nixos/_mixins/backups/composition.nix
        ../../nixos/_mixins/maintenance
        {
          options.host.observability.enable = lib.mkEnableOption "observability";
        }
        ../../common/_mixins/observability/textfiles.nix
        ./lib/sops.nix
      ];

      _module.args.backupConfigurations = lib.mapAttrs (
        _: node: builtins.removeAttrs node [ "config" ]
      ) nodes;

      environment.etc."check-backups".source = pkgs.writeShellScript "check-backups" ''
        exec ${lib.escapeShellArgs config.host.maintenance.guards.systemd}
      '';

      environment.systemPackages = [ pkgs.curl ];
      services.prometheus.exporters.node = {
        enable = true;
        listenAddress = "127.0.0.1";
        enabledCollectors = [ "textfile" ];
        extraFlags = map (dir: "--collector.textfile.directory=${dir}") (
          builtins.attrValues config.host.observability.nodeExporter.textfile.directories
        );
      };

      _module.args.fleetInventory.maintenanceSchedules.${config.networking.hostName} = lib.mapAttrs (
        name: job: {
          inherit (job)
            actions
            durationMinutes
            recoveryMinutes
            every
            ;
          start =
            {
              pki-rotate = {
                hour = 0;
                minute = 40;
              };
              kanidm-backup = {
                hour = 1;
                minute = 2;
              };
              backup = {
                hour = 1;
                minute = 12;
              };
              offload-client = {
                hour = 1;
                minute = 37;
              };
              offload-server = {
                hour = 2;
                minute = 14;
              };
              prune-client = {
                hour = 3;
                minute = 23;
                weekday = "Sun";
              };
              prune-server = {
                hour = 3;
                minute = 52;
                weekday = "Sun";
              };
            }
            .${name};
        }) config.host.maintenance.jobs;
    };

  nodes = {
    server = {
      virtualisation.diskSize = 2 * 1024;
      systemd.services.restic-client-cloud-offload.preStart = pauseJob;
      systemd.services.restic-client-cloud-prune.preStart = pauseJob;

      environment.etc = {
        "ssh/ssh_host_ed25519_key" = {
          source = fixtures + "/server-key";
          mode = "0600";
        };
        "ssh/ssh_host_ed25519_key.pub".source = fixtures + "/server-key.pub";
      };

      services = {
        postgresql = {
          enable = true;
          ensureDatabases = [ "attic" ];
        };
        garage = {
          enable = true;
          package = pkgs.garage_2;
          settings = {
            rpc_bind_addr = "127.0.0.1:3901";
            rpc_public_addr = "127.0.0.1:3901";
            rpc_secret = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
            replication_factor = 1;
            s3_api = {
              s3_region = "us-east-1";
              api_bind_addr = "127.0.0.1:9000";
            };
          };
        };
        openssh = {
          hostKeys = [
            {
              path = "/etc/ssh/ssh_host_ed25519_key";
              type = "ed25519";
            }
          ];
          settings.PasswordAuthentication = false;
        };
      };

      host.backups.destination.server = "server";
      host.backups.sources.attic.database = {
        type = "postgresql";
        stagingDir = "/var/lib/attic-backup/latest";
      };
      host.backups.server = {
        repositoryRoot = "/srv/restic";
        offsite = {
          backend = "s3";
          endpoint = "http://127.0.0.1:9000";
          bucket = "backups";
        };
      };

      testSupport.sops.values = {
        "backup/restic/client/cloud/localPassword" = password;
        "backup/restic/client/cloud/password" = password;
        "backup/restic/server/cloud/localPassword" = password;
        "backup/restic/server/cloud/password" = password;
        "backup/restic/cloud/b2/applicationKeyId" = s3AccessKey;
        "backup/restic/cloud/b2/applicationKey" = s3SecretKey;
      };
    };

    client =
      { lib, ... }:
      let
        certs = import (pkgs.path + "/nixos/tests/common/acme/server/snakeoil-certs.nix");
        preparation = pkgs.writeShellApplication {
          name = "prepare-backup-test";
          runtimeInputs = [ pkgs.coreutils ];
          text = ''
            ${pauseJob}
            if test -e /run/fail-backup-preparation; then
              exit 1
            fi
            install -d -m 0750 /var/lib/backup-test/staged
            count=0
            if test -e /var/lib/backup-test/preparation-count; then
              count=$(< /var/lib/backup-test/preparation-count)
            fi
            printf '%s\n' "$((count + 1))" > /var/lib/backup-test/preparation-count
            cp /var/lib/backup-test/source.txt /var/lib/backup-test/staged/source.txt
          '';
        };
      in
      {
        imports = [
          ../../nixos/_mixins/pki/maintenance.nix
          ../../nixos/_mixins/sso/provider/kanidm-server.nix
          { options.host.pki.server = lib.mkOption { default = { }; }; }
        ];

        # Exercise the real schedule and guard without issuing certificates or opening a PR.
        systemd.services.pki-rotate = {
          serviceConfig.Type = "oneshot";
          script = pauseJob;
        };

        _module.args.kanidmModel = {
          enabled = true;
          idPublicHost = certs.domain;
          kanidmPort = 18085;
        };

        environment.etc."kanidm-test.crt".source = certs.${certs.domain}.cert;
        environment.etc."kanidm-test.key".source = certs.${certs.domain}.key;
        services.kanidm.server.settings = {
          tls_chain = "/etc/kanidm-test.crt";
          tls_key = "/etc/kanidm-test.key";
        };
        # Start Kanidm after setting the VM clock so its first scheduled wait is short.
        services.timesyncd.enable = false;
        systemd.services.kanidm.wantedBy = lib.mkForce [ ];

        programs.ssh.knownHosts.server = {
          hostNames = [ "server" ];
          publicKeyFile = fixtures + "/server-key.pub";
        };

        systemd.services.prepare-backup-test = {
          description = "Prepare the backup test artifact";
          serviceConfig = {
            Type = "oneshot";
            ExecStart = lib.getExe preparation;
          };
        };

        systemd.tmpfiles.rules = [
          "d /var/lib/backup-test 0750 root root -"
          "d /var/lib/backup-test/archives 0750 root root -"
        ];

        host.backups = {
          destination = {
            server = "server";
            publicKey = builtins.readFile (fixtures + "/client-key.pub");
          };
          sources.test = {
            title = "Backup Test";
            paths = [ "/var/lib/backup-test/archives" ];
            preparation = {
              service = "prepare-backup-test";
              paths = [ "/var/lib/backup-test/staged" ];
            };
          };
        };

        testSupport.sops = {
          values."backup/restic/local/password" = password;
          sources."backup/restic/local/ssh/privateKey" = clientPrivateKey;
        };
      };
  };

  testScript = ''
    CLOUD_REPOSITORY = "s3:http://127.0.0.1:9000/backups/client"
    S3_ACCESS_KEY = ${builtins.toJSON s3AccessKey}
    S3_SECRET_KEY = ${builtins.toJSON s3SecretKey}
  ''
  + builtins.readFile (fixtures + "/test.py");
}
