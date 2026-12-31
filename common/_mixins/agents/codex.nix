{
  config,
  lib,
  pkgs,
  ...
}:
let
  username = config.host.username;
  users = config.home-manager.users;
  hmConfig = users.${username};
  cfg = hmConfig.programs.codex;
  codexHome = hmConfig.home.sessionVariables.CODEX_HOME or "${hmConfig.home.homeDirectory}/.codex";
  configFile = lib.removePrefix "${hmConfig.home.homeDirectory}/" "${codexHome}/config.toml";
  clients = lib.mapAttrs (
    _: user:
    import ../../../hm/_mixins/dev/agents/codex/mcp.nix {
      inherit lib;
      config = user;
      osConfig = config;
    }
  ) (lib.filterAttrs (_: user: user.programs.codex.enable) users);
  primary = clients.${username};
  environments = lib.filterAttrs (_: client: client.environment != { }) clients;
  settings = lib.recursiveUpdate cfg.settings (
    lib.optionalAttrs (environments != { }) {
      shell_environment_policy.exclude = builtins.attrNames primary.environment;
    }
  );
  generatedConfig = (pkgs.formats.toml { }).generate "codex-system-config" settings;
in
{
  config = {
    assertions = lib.mapAttrsToList (name: client: {
      assertion =
        name == username
        || (
          cfg.enable
          && !primary.needsTemplate
          && client.settings == builtins.intersectAttrs client.settings primary.settings
        );
      message = "Codex user ${name} needs MCP servers compatible with the shared system configuration.";
    }) clients;

    environment.etc."codex/config.toml" = lib.mkIf cfg.enable {
      source =
        if primary.needsTemplate then config.sops.templates."codex-config.toml".path else generatedConfig;
    };

    sops.templates = {
      "codex-config.toml" = lib.mkIf (cfg.enable && primary.needsTemplate) {
        owner = username;
        file = generatedConfig;
      };
    }
    // lib.mapAttrs' (
      name: client:
      lib.nameValuePair "codex-${name}.env" {
        owner = name;
        mode = "0400";
        content = lib.concatStrings (
          lib.mapAttrsToList (key: value: "${key}='${value}'\n") client.environment
        );
      }
    ) environments;

    home-manager.sharedModules = [
      (
        {
          config,
          lib,
          osConfig,
          ...
        }:
        let
          name = config.home.username;
        in
        {
          home.file.".codex/.env" = lib.mkIf (builtins.hasAttr name environments) {
            source = config.lib.file.mkOutOfStoreSymlink osConfig.sops.templates."codex-${name}.env".path;
          };
        }
      )
    ];

    # Keep Codex's user config writable. Declarative settings are loaded from the
    # lower-precedence system layer, while the app and CLI own the user layer.
    home-manager.users.${username}.home.file.${configFile} = lib.mkIf cfg.enable {
      enable = lib.mkForce false;
    };
  };
}
