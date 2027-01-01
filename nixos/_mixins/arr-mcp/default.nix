{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.arr-mcp;
  inherit (lib) mkOption types;
  serviceConfig =
    name: service:
    {
      inherit (service) url;
      permissions = {
        safe_write = false;
        destructive = false;
      };
    }
    // lib.optionalAttrs (name == "jellyfin") {
      default_user = cfg.jellyfinUser;
      allow_other_users = false;
    };
  settings = pkgs.writeText "arr-mcp-settings.json" (
    builtins.toJSON {
      services = lib.mapAttrs serviceConfig cfg.backends;
      auth = {
        allowed_hosts = cfg.allowedHosts;
        trusted_proxies = [ "127.0.0.1" ];
        allow_token_in_url = false;
      };
    }
  );
in
{
  options.services.arr-mcp = {
    enable = lib.mkEnableOption "read-only media MCP server";
    package = lib.mkPackageOption pkgs "arr-mcp" { };
    port = mkOption {
      type = types.port;
      default = 6060;
    };
    callerHashFile = mkOption {
      type = types.str;
      description = "File containing sha256:<hex> of the read-only MCP bearer token.";
    };
    allowedHosts = mkOption {
      type = types.listOf types.nonEmptyStr;
      description = "Explicit HTTP host allowlist for the reverse proxy.";
    };
    jellyfinUser = mkOption {
      type = types.nonEmptyStr;
      default = "media-mcp";
      description = "Dedicated non-administrator Jellyfin account for library reads.";
    };
    backends = mkOption {
      type = types.attrsOf (
        types.submodule {
          options = {
            url = mkOption { type = types.nonEmptyStr; };
            apiKeyFile = mkOption { type = types.str; };
          };
        }
      );
      description = "Read-only media services and their existing credential file references.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion =
          cfg.backends != { }
          && lib.all (
            name:
            builtins.elem name [
              "radarr"
              "sonarr"
              "jellyfin"
            ]
          ) (builtins.attrNames cfg.backends);
        message = "arr-mcp requires at least one of the tested Radarr, Sonarr and Jellyfin backends.";
      }
      {
        assertion = cfg.allowedHosts != [ ] && lib.all (name: name != "*") cfg.allowedHosts;
        message = "arr-mcp requires an explicit host allowlist.";
      }
    ];

    systemd.services.arr-mcp = {
      description = "Read-only media stack MCP server";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      after = [ "network-online.target" ];
      environment = {
        ARR_MCP_CONFIG_DIR = "/var/lib/arr-mcp";
        ARR_MCP_PORT = toString cfg.port;
        NODE_EXTRA_CA_CERTS = "/etc/ssl/certs/ca-bundle.crt";
      };
      serviceConfig = {
        DynamicUser = true;
        StateDirectory = "arr-mcp";
        StateDirectoryMode = "0700";
        UMask = "0077";
        LoadCredential = [
          "caller-hash:${cfg.callerHashFile}"
        ]
        ++ lib.mapAttrsToList (name: service: "${name}-key:${service.apiKeyFile}") cfg.backends;
        ExecStartPre = "${lib.getExe pkgs.python3} ${./configure.py} ${settings}";
        ExecStart = lib.getExe cfg.package;
        Restart = "on-failure";
        RestartSec = "5s";
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        RestrictSUIDSGID = true;
        RestrictAddressFamilies = [
          "AF_UNIX"
          "AF_INET"
          "AF_INET6"
        ];
      };
    };
  };
}
