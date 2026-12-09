{ pkgs, ... }:
let
  inherit (pkgs) lib;
  arrServices = [
    "sonarr"
    "radarr"
    "lidarr"
    "prowlarr"
  ];
  metadataPki =
    lib.genAttrs
      [
        "skyhook.sonarr.tv"
        "api.radarr.video"
        "api.lidarr.audio"
        "indexer.test"
      ]
      (
        hostname:
        import ./lib/tls-pki.nix {
          inherit pkgs;
          serverName = if hostname == "skyhook.sonarr.tv" then "*.sonarr.tv" else hostname;
        }
      );
in
pkgs.testers.runNixOSTest {
  name = "arr-otel";

  nodes.machine = {
    imports = [
      ./tracing/collector.nix
    ]
    ++ lib.concatMap (name: [
      (import ../../nixos/_mixins/servarr/options.nix { inherit name; })
      (import ../../nixos/_mixins/servarr/tracing.nix { inherit name; })
    ]) arrServices;
    virtualisation.memorySize = 6144;
    virtualisation.cores = 4;
    environment.systemPackages = [ pkgs.curl ];
    host = lib.genAttrs arrServices (_: {
      tracing.enable = true;
    });
    networking.hosts."127.0.0.1" = [ "services.sonarr.tv" ] ++ builtins.attrNames metadataPki;
    security.pki.certificateFiles = lib.mapAttrsToList (_: pki: "${pki}/ca.crt") metadataPki;

    services =
      lib.genAttrs arrServices (name: {
        enable = true;
        package = pkgs.${name};
        settings.auth.apiKey = "arr-otel-api-key";
      })
      // {
        # Keep migration logs in the journal without flooding the VM's serial console.
        journald.settings.Journal.MaxLevelConsole = lib.mkForce "warning";
        nginx = {
          enable = true;
          virtualHosts = lib.mapAttrs (hostname: pki: {
            serverAliases = lib.optional (hostname == "skyhook.sonarr.tv") "services.sonarr.tv";
            forceSSL = true;
            sslCertificate = "${pki}/server.crt";
            sslCertificateKey = "${pki}/server.key";
            locations."/".proxyPass = "http://127.0.0.1:18080";
          }) metadataPki;
        };
      };
    environment.etc."arr-otel-fixtures.json".text = builtins.toJSON {
      "/v2/tvdb/shows/eng/1/official" = ./nfs-btrfs-reflink/sonarr-metadata.json;
      "/v1/dailyseries" = pkgs.writeText "daily-series.json" (builtins.toJSON [ ]);
      "/v1/movie/1" = ./nfs-btrfs-reflink/radarr-metadata.json;
      "/api/v0.4/artist/11111111-1111-4111-8111-111111111111" = ./nfs-btrfs-reflink/lidarr-artist.json;
      "/api?t=caps" = ./arr-otel/caps.xml;
      "/api?t=search" = ./arr-otel/search.xml;
    };
    systemd.services =
      lib.genAttrs arrServices (_: {
        environment.OTEL_BSP_SCHEDULE_DELAY = "100";
      })
      // {
        test-metadata = {
          wantedBy = [ "multi-user.target" ];
          serviceConfig.ExecStart = "${pkgs.python3}/bin/python ${./arr-otel/metadata.py}";
        };
      };
  };

  testScript = builtins.readFile ./arr-otel/test.py;
}
