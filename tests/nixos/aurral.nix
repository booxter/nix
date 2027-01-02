{ inputs, pkgs, ... }:
let
  fixtures = ./aurral;
  inherit (pkgs) lib;
  lidarrApiKey = "lidarr-test-api-key";
  apiKey = "aurral-test-api-key-with-at-least-32-characters";
in
pkgs.testers.runNixOSTest {
  name = "aurral";
  node.specialArgs = { inherit inputs; };
  containers.machine = {
    imports = [
      inputs.apinix.nixosModules.default
      inputs.sops-nix.nixosModules.sops
      ../../nixos/_mixins/aurral/composition.nix
      ./lib/sops.nix
    ];

    _module.args.storageConfigurations = { };
    fileSystems."/srv/durable" = {
      device = "none";
      fsType = "tmpfs";
    };

    networking.hostName = "aurral-node";

    host = {
      realm = "test";
      network = {
        lanDomain = "test.invalid";
        publicDomain = "example.invalid";
      };
      site.timeZone = "Etc/UTC";
      aurral = {
        storageClaim = "media";
        libraryRoots = [ "/srv/media/library/music" ];
        publicHostName = "music.example.invalid";
      };
      storage = {
        claims.media = {
          provider = "aurral-node";
          resource = "media";
          mountPoint = "/srv/media";
          directories."library/music" = {
            group = "media";
            mode = "0755";
          };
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
        groups = [
          "media-admins"
          "media-users"
        ];
        applications.aurral.roles = {
          admin = "media-admins";
          user = "media-users";
        };
        users = {
          admin.groups = [
            "media-admins"
            "media-users"
          ];
          listener.groups = [ "media-users" ];
        };
      };
    };

    services.aurral.apinix = {
      settings.server = {
        integrations.ticketmaster.searchRadiusMiles = 50;
        integrations.ytdlp.priority = 45;
        qualityProfile.cutoff = "flac-standard";
      };
      resources.plugins.lidarr = {
        enabled = true;
        priority = 30;
      };
    };

    services.nginx.enable = true;
    sops.placeholder."aurral/apiKey" = apiKey;
    testSupport.sops.values = {
      "aurral/apiKey" = apiKey;
      "aurral/ticketmasterApiKey" = "ticketmaster-test";
      "lidarr/apiKey" = lidarrApiKey;
    };

    systemd.services.fake-lidarr = {
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      serviceConfig = {
        ExecStart = lib.escapeShellArgs [
          "${pkgs.python3}/bin/python"
          "${fixtures}/fake-lidarr.py"
          "--api-key"
          lidarrApiKey
          "--port"
          "8686"
        ];
        Restart = "on-failure";
      };
    };

    environment.systemPackages = [ pkgs.curl ];
  };

  testScript = ''
    AURRAL_URL = "http://127.0.0.1:3001"
    CURL = ${builtins.toJSON (lib.getExe pkgs.curl)}
    LIDARR_API_KEY = ${builtins.toJSON lidarrApiKey}
    LIDARR_URL = "http://127.0.0.1:8686"
  ''
  + builtins.readFile (fixtures + "/test.py");
}
