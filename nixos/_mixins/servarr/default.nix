{
  extraOptions ? { },
  media ? true,
  name,
}:
{
  config,
  lib,
  ...
}:
let
  cfg = config.host.${name};
  port = config.services.${name}.settings.server.port;
  apiKeySecret = "${name}/apiKey";
  apiKeyEnvironment = "${name}-api-key.env";
in
{
  imports = [
    (import ./options.nix { inherit name extraOptions; })
    (import ./tracing.nix { inherit name; })
  ];

  config = lib.mkIf (cfg != null) (
    lib.mkMerge [
      {
        services.${name} = {
          enable = true;
          dataDir = cfg.stateDir;
          apinix.apiKeyFile = config.sops.secrets.${apiKeySecret}.path;
          settings = {
            auth = {
              method = "External";
              required = "Enabled";
            };
            log.analyticsEnabled = false;
            server.bindaddress = "127.0.0.1";
            update = {
              automatically = false;
              mechanism = "external";
            };
          };
        };

        systemd.services."apinix-${name}".serviceConfig = {
          Restart = "on-failure";
          RestartSec = "30s";
          UMask = "0077";
        };

        host.web.services.${name} = {
          upstream = "http://127.0.0.1:${toString port}";
          auth.policy = "media-admin";
        };

        host.web.api.${name} = {
          service = name;
          interface = name;
          localUnit = "${name}.service";
          allowedCidrs = [ "${config.host.network.ipAddress}/32" ];
          authentication.apiKey.source = config.sops.secrets.${apiKeySecret}.path;
        };

        host.backups.sources.${name} = {
          title = lib.strings.toSentenceCase name;
          paths = [ "${cfg.stateDir}/Backups" ];
        };
      }
      {
        sops.secrets.${apiKeySecret} = { };

        sops.templates.${apiKeyEnvironment} = {
          content = ''
            ${lib.toUpper name}__AUTH__APIKEY=${config.sops.placeholder.${apiKeySecret}}
          '';
          restartUnits = [ "${name}.service" ];
        };

        services.${name}.environmentFiles = [ config.sops.templates.${apiKeyEnvironment}.path ];
      }
      (lib.optionalAttrs media {
        services.${name} = {
          user = name;
          group = "media";
        };

        host.storage.claims.media.attachments.${name} = { };

        systemd.services.${name}.serviceConfig.UMask = lib.mkForce "0002";

        users.users.${name}.isSystemUser = true;
      })
    ]
  );
}
