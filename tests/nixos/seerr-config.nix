{ pkgs, ... }:
let
  key = "fixture-arr-key";
  keyFile = toString (pkgs.writeText "arr-key" key);
  profiles = (import ../../nixos/srvarr/servarr-profiles.nix { inherit (pkgs) lib; }).services;
  manager = name: {
    enable = true;
    settings.auth.apiKey = key;
    declarative = {
      enable = true;
      apiKeyFile = keyFile;
      inherit (profiles.${name}.declarative) resources;
    };
  };
  integration = {
    hostname = "127.0.0.1";
    port = 7878;
    useSsl = false;
    is4k = false;
    isDefault = true;
    activeDirectory = "/media";
    activeProfileName = "Default HD";
  };
  fixtures = ./seerr-config;
  tvdbPki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "api4.thetvdb.com";
  };
  fixtureService = kind: port: extraArguments: {
    wantedBy = [ "multi-user.target" ];
    serviceConfig.ExecStart = pkgs.lib.escapeShellArgs (
      [
        "${pkgs.python3}/bin/python"
        "${fixtures}/fixture.py"
        kind
        "--port"
        (toString port)
      ]
      ++ extraArguments
    );
  };
in
pkgs.testers.runNixOSTest {
  name = "seerr-config";

  containers.machine = {
    imports = [
      ../../nixos/_mixins/seerr/declarative.nix
      (import ../../nixos/_mixins/servarr/declarative.nix { name = "radarr"; })
      (import ../../nixos/_mixins/servarr/declarative.nix { name = "sonarr"; })
    ];
    services.radarr = pkgs.lib.recursiveUpdate (manager "radarr") {
      declarative.resources.rootfolder = {
        "/media" = { };
        "/family" = { };
      };
    };
    services.sonarr = manager "sonarr";

    environment.systemPackages = [ pkgs.curl ];
    networking.hosts."127.0.0.1" = [ "api4.thetvdb.com" ];
    security.pki.certificateFiles = [ "${tvdbPki}/ca.crt" ];

    systemd.tmpfiles.rules = [
      "d /media 0755 radarr radarr -"
      "d /family 0755 radarr radarr -"
      "f /run/jellyfin-key 0400 root root - managed-jellyfin-key"
      "f /run/telegram-token 0400 root root - initial-telegram-token"
      "f /run/telegram-chat-id 0400 root root - 12345"
    ];
    systemd.services = {
      fixture-jellyfin = fixtureService "jellyfin" 8096 [ ];
      fixture-proxy = fixtureService "proxy" 5056 [ ];
      fixture-tvdb = fixtureService "tvdb" 443 [
        "--certificate"
        "${tvdbPki}/server.crt"
        "--key"
        "${tvdbPki}/server.key"
      ];

      # Bootstrap the first administrator through Seerr before reconciliation.
      seerr-config.unitConfig.ConditionPathExists = "/run/seerr-test-ready";
      seerr.environment.NODE_EXTRA_CA_CERTS = "${tvdbPki}/ca.crt";
    };

    services.seerr = {
      enable = true;
      stateRevision = 1;
      declarative = {
        enable = true;
        interval = "3s";
        url = "http://127.0.0.1:5056";
        secretFiles = {
          "radarr.Movies.apiKey" = keyFile;
          "radarr.Family.apiKey" = keyFile;
          "sonarr.Shows.apiKey" = keyFile;
          "jellyfin.apiKey" = "/run/jellyfin-key";
          "telegram.options.botAPI" = "/run/telegram-token";
          "telegram.options.chatId" = "/run/telegram-chat-id";
        };
        settings = {
          main.applicationTitle = "Declarative requests";
          network = {
            forceIpv4First = true;
            apiRequestTimeout = 17000;
            proxy.user = "managed-proxy-user";
          };
          sonarr.Shows = integration // {
            port = 8989;
            tags = [ ];
          };
          radarr.Movies = integration;
          radarr.Family = integration // {
            activeDirectory = "/family";
            activeProfileName = "Family HD";
            isDefault = false;
            minimumAvailability = "released";
            tags = [ ];
            baseUrl = "";
            syncEnabled = false;
            preventSearch = false;
            tagRequests = false;
          };
          telegram = {
            enabled = true;
            types = 2;
          };
          jellyfin.externalHostname = "https://watch.example.test";
          libraries.movies.enabled = true;
          jobs.jellyfin-full-scan.schedule = "0 17 3 * * *";
          metadata = {
            tv = "tvdb";
            anime = "tvdb";
          };
        };
      };
    };
  };

  testScript = builtins.readFile (fixtures + "/test.py");
}
