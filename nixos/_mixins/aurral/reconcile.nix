{ config, lib, ... }:
let
  model = import ./model.nix { inherit config; };
  inherit (model) cfg;
  inherit (config.sops) secrets;
  lidarrPort = config.services.lidarr.settings.server.port;
  localAccess = {
    PrivateDevices = true;
    RestrictAddressFamilies = [ "AF_INET" ];
    IPAddressAllow = "localhost";
    IPAddressDeny = "any";
  };
in
{
  config = lib.mkIf (cfg != null) {
    sops.secrets = {
      "aurral/apiKey".restartUnits = [
        "aurral.service"
        "apinix-aurral.service"
      ];
      "aurral/ticketmasterApiKey".restartUnits = [ "apinix-aurral.service" ];
      "lidarr/apiKey".restartUnits = [ "apinix-aurral.service" ];
    };
    sops.templates."aurral.env" = {
      content = ''
        AURRAL_API_KEY=${config.sops.placeholder."aurral/apiKey"}
      '';
      restartUnits = [ "aurral.service" ];
    };

    services.aurral = {
      environmentFile = config.sops.templates."aurral.env".path;
      apinix = {
        enable = true;
        apiKeyFile = secrets."aurral/apiKey".path;
        provision.proxyAuth = true;
        settings.server = {
          security.localNetworkBypass.enabled = false;
          downloadFolderPath = model.flowDir;
          integrations.ticketmaster.apiKeyFile = secrets."aurral/ticketmasterApiKey".path;
        };
        resources = {
          libraryFolders = lib.genAttrs cfg.libraryRoots (_: { });
          plugins.lidarr = {
            capabilities.downloadSource = true;
            settings = {
              url = "http://127.0.0.1:${toString lidarrPort}";
              apiKeyFile = secrets."lidarr/apiKey".path;
            };
          };
        };
      };
    };

    systemd.services.apinix-aurral-setup.serviceConfig = localAccess;
    systemd.services.apinix-aurral.serviceConfig = localAccess;
  };
}
