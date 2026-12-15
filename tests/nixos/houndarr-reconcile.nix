{ pkgs, ... }:
let
  fixtures = ./houndarr-reconcile;
  arrAddress = "192.168.1.1";
  arrPort = 9443;
  apiKey = "integration-test-api-key";
  serverName = "lidarr.example.test";
  credential = pkgs.writeText "houndarr-test-lidarr-api-key" apiKey;
  testPki = import ./lib/tls-pki.nix { inherit pkgs serverName; };
in
pkgs.testers.runNixOSTest {
  name = "houndarr-reconcile";

  nodes = {
    arr = {
      networking.firewall.allowedTCPPorts = [ arrPort ];
      systemd.services.fake-lidarr = {
        wantedBy = [ "multi-user.target" ];
        after = [ "network.target" ];
        serviceConfig = {
          ExecStart = pkgs.lib.escapeShellArgs [
            "${pkgs.python3}/bin/python"
            "${fixtures}/fake-lidarr.py"
            "--api-key"
            apiKey
            "--certificate"
            "${testPki}/server.crt"
            "--key"
            "${testPki}/server.key"
            "--port"
            (toString arrPort)
          ];
          Restart = "on-failure";
        };
      };
    };

    reconciler =
      { config, lib, ... }:
      let
        cfg = config.host.houndarr;
        python = pkgs.python3.withPackages (_: cfg.package.dependencies);
      in
      {
        imports = [
          ../../nixos/_mixins/houndarr/reconciliation.nix
          ../../nixos/_mixins/web/api.nix
          ../../nixos/_mixins/web/options.nix
        ];

        networking.hosts.${arrAddress} = [ serverName ];
        security.pki.certificateFiles = [ "${testPki}/ca.crt" ];
        services.nginx.enable = true;
        environment.systemPackages = [
          (pkgs.writeShellScriptBin "saved-instance" ''
            export PYTHONPATH=${cfg.package}/${pkgs.python3.sitePackages}
            exec ${python}/bin/python ${fixtures}/saved-instance.py ${lib.escapeShellArg cfg.stateDir}
          '')
        ];

        host = {
          houndarr = {
            enable = true;
            instances.catalog = {
              api = "catalog";
              displayName = "Initial catalog";
              settings = {
                search_order = "random";
                lidarr_search_mode = "artist_context";
              };
            };
          };
          web = {
            services.lidarr = {
              upstream = "http://127.0.0.1:8686";
              internal.serverName = serverName;
            };
            api.catalog = {
              service = "lidarr";
              interface = "lidarr";
              allowedCidrs = [ "${arrAddress}/32" ];
              authentication.apiKey.source = "${credential}";
            };
          };
        };

        specialisation.updated.configuration.host.houndarr.instances.catalog = {
          displayName = lib.mkForce "Music catalog";
          settings = lib.mkForce {
            batch_size = 7;
            cooldown_days = 5;
            tag_filter_upgrade_exclude = [ "Archive" ];
          };
        };
      };
  };

  testScript = ''
    UPDATED_SYSTEM = "/run/current-system/specialisation/updated"
  ''
  + builtins.readFile (fixtures + "/test.py");
}
