{ config, lib, ... }:
let
  cfg = config.services.arr-mcp;
  hostName = config.host.web.services.arr-mcp.internal.serverName;
  secretFile = name: config.sops.secrets."${name}".path;
in
{
  imports = [ ../_mixins/arr-mcp ];

  services.arr-mcp = {
    enable = true;
    allowedHosts = [ hostName ];
    callerHashFile = secretFile "arr-mcp/callerHash";
    backends = {
      radarr = {
        url = "http://127.0.0.1:${toString config.services.radarr.settings.server.port}";
        apiKeyFile = secretFile "radarr/apiKey";
      };
      sonarr = {
        url = "http://127.0.0.1:${toString config.services.sonarr.settings.server.port}";
        apiKeyFile = secretFile "sonarr/apiKey";
      };
      jellyfin = {
        url = "https://jf.${config.host.network.publicDomain}";
        apiKeyFile = secretFile "arr-mcp/jellyfinUserToken";
      };
    };
  };

  sops.secrets =
    lib.genAttrs [ "arr-mcp/callerHash" "arr-mcp/jellyfinUserToken" "radarr/apiKey" "sonarr/apiKey" ]
      (_: {
        restartUnits = [ "arr-mcp.service" ];
      });

  systemd.services.arr-mcp = {
    after = [
      "sops-install-secrets.service"
      "radarr.service"
      "sonarr.service"
    ];
    requires = [ "sops-install-secrets.service" ];
    serviceConfig.InaccessiblePaths = [
      "-/data/media"
      "-/data/.state"
    ];
  };

  host.web.services.arr-mcp = {
    upstream = "http://127.0.0.1:${toString cfg.port}";
    internal = {
      path = "= /mcp";
      proxyWebsockets = false;
      locationExtraConfig = ''
        proxy_buffering off;
        proxy_read_timeout 120s;
        access_log off;
      '';
    };
  };

  services.nginx.virtualHosts.internal-https-arr-mcp.locations."/" = {
    return = "404";
  };
}
