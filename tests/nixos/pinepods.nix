{ inputs, pkgs, ... }:
let
  fixtures = ./pinepods;
  inherit (pkgs) lib;
  localMedia = pkgs.runCommand "pinepods-test-media" { } ''
    mkdir -p "$out/_artwork"
    for name in first later other; do
      mkdir -p "$out/$name"
      ${lib.getExe' pkgs.sox "sox"} -n -r 8000 -c 1 "$out/$name/episode.wav" trim 0 60
    done
  '';
  testPki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "ollama";
    clientName = "pinepods.podcast-node";
  };
  webPki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "*.example.invalid";
  };
in
pkgs.testers.runNixOSTest {
  name = "pinepods";

  nodes.machine = {
    imports = [
      inputs.sops-nix.nixosModules.sops
      ../../nixos/_mixins/pinepods/composition.nix
      ../../nixos/_mixins/backups/artifacts.nix
      ./lib/sops.nix
    ];

    _module.args.backupTopology = { };
    _module.args.storageConfigurations = { };
    _module.args.outputs.nixosConfigurations.ollama.config.host = {
      realm = "test";
      ollama.models."test-model" = { };
      web.services.ollama.internal.serverName = "ollama";
    };

    virtualisation.memorySize = 4096;
    systemd.services.pinepods.serviceConfig.BindReadOnlyPaths = [
      "${localMedia}:/opt/pinepods/local-media"
    ];

    networking.hostName = "podcast-node";
    networking.hosts."127.0.0.1" = [
      "pinepods.example.invalid"
      "pod.example.invalid"
    ];

    host = {
      realm = "test";
      pinepods = {
        ollamaHost = "ollama";
        adDetectionModel = "test-model";
        settings = {
          downloadsEnabled = true;
          selfServiceEnabled = false;
          podping.enabled = false;
          ytDlp = {
            auto_update = false;
            channel = "stable";
          };
          downloadMetadata = {
            folder_cover = false;
            episode_cover = false;
            metadata_sidecar = false;
            metadata_format = "both";
            metadata_subfolder = true;
          };
        };
        subscriptions = {
          autoDownload = true;
          autoTranscribe = true;
          autoAdDetect = true;
          adSkipAutoActivate = false;
        };
      };
      pki.authority = {
        hostName = "ollama";
        rootCaCertificate = "${testPki}/ca.crt";
      };
      network.publicDomain = "example.invalid";
      site.timeZone = "Etc/UTC";
      storage = {
        claims.media = {
          provider = "podcast-node";
          resource = "media";
          mountPoint = "/srv/podcasts";
        };
        resources.media = {
          volume = "durable";
          relativePath = ".";
          directoryDefaults = {
            owner = "root";
            group = "media";
            mode = "0755";
          };
        };
        volumes.durable = {
          mountPoint = "/srv/durable";
          device = "none";
          fsType = "tmpfs";
        };
      };
      sso = {
        providerHost = "identity";
        groups = [
          "podcast-admins"
          "podcast-users"
        ];
        applications.pinepods = {
          roles = {
            admin = "podcast-admins";
            user = "podcast-users";
          };
          bootstrapOwner = "owner";
        };
        users.owner = {
          mailAddressSopsKey = "directory/users/owner/mail";
          groups = [
            "podcast-admins"
            "podcast-users"
          ];
        };
      };
      web.services.pinepods = {
        internal.serverName = "pinepods.example.invalid";
        public.hostName = "pod.example.invalid";
      };
    };

    sops.placeholder."pinepods/oidc/client_secret" = "oidc-secret";

    testSupport.sops.values = {
      "pinepods/subscriptions/api_key" = "stale-test-key";
      "pinepods/bootstrap/password" = "test-password";
      "directory/users/owner/mail" = "owner@example.invalid";
      "pinepods/oidc/client_secret" = "oidc-secret";
    };

    # Install the account and subscription fixtures before running the policy.
    systemd.timers.pinepods-subscriptions.wantedBy = lib.mkForce [ ];
    testSupport.sops.sources = {
      internal-https-pinepods-server-crt = "${webPki}/server.crt";
      internal-https-pinepods-server-key = "${webPki}/server.key";
      internal-pki-client-pinepods-ollama-crt = "${testPki}/client.crt";
      internal-pki-client-pinepods-ollama-key = "${testPki}/client.key";
    };

    # The VM provides the storage claim as an already-mounted test fixture.
    systemd.tmpfiles.rules = [
      "d /srv/podcasts/podcasts/pinepods 0750 pinepods media - -"
    ];
  };

  # A real mTLS endpoint supplies model discovery without downloading an LLM.
  nodes.ollama = {
    environment.systemPackages = [
      pkgs.curl
      pkgs.netcat-openbsd
    ];
    networking.firewall.allowedTCPPorts = [ 443 ];
    services.nginx = {
      enable = true;
      virtualHosts.ollama = {
        forceSSL = true;
        sslCertificate = "${testPki}/server.crt";
        sslCertificateKey = "${testPki}/server.key";
        extraConfig = ''
          ssl_client_certificate ${testPki}/ca.crt;
          ssl_verify_client on;
        '';
        locations."/api/tags".return = "200 '${
          builtins.toJSON { models = [ { name = "test-model"; } ]; }
        }'";
      };
    };
  };

  testScript = ''
    WEB_CA = ${builtins.toJSON "${webPki}/ca.crt"}
    CLIENT_CERT = ${builtins.toJSON "${testPki}/client.crt"}
    CLIENT_KEY = ${builtins.toJSON "${testPki}/client.key"}
    JQ = ${builtins.toJSON (lib.getExe pkgs.jq)}
    YT_DLP = ${builtins.toJSON (lib.getExe pkgs.yt-dlp)}
    YT_DLP_VERSION = ${builtins.toJSON pkgs.yt-dlp.version}
  ''
  + builtins.readFile (fixtures + "/test.py");
}
