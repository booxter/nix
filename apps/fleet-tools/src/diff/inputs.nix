let
  flake = builtins.getFlake (builtins.getEnv "DIFF_FLAKE_REF");
  kind = builtins.getEnv "DIFF_TARGET_KIND";
  name = builtins.getEnv "DIFF_MACHINE";
  inherit (flake.${kind + "Configurations"}.${name}) config pkgs;

  nginx = config.services.nginx;
  execStart = config.systemd.services.nginx.serviceConfig.ExecStart;
  configMatch = builtins.match ".* -c '([^']+)'.*" execStart;
  nginxConfig =
    if kind != "nixos" || !nginx.enable then
      null
    else if nginx.enableReload then
      toString config.environment.etc."nginx/nginx.conf".source
    else if configMatch != null then
      builtins.head configMatch
    else
      throw "Unable to find the rendered nginx config in ExecStart: ${execStart}";

  entryName = entry: if builtins.isString entry then entry else entry.name;
  inputs = {
    nginx = nginxConfig;
    users = builtins.mapAttrs (_: user: {
      activation = toString user.home.activationPackage;
      session = toString user.home.sessionVariablesPackage;
    }) (config.home-manager.users or { });
    homebrew =
      if kind == "darwin" then
        {
          enabled = config.homebrew.enable;
          brews = map entryName config.homebrew.brews;
          casks = map entryName config.homebrew.casks;
          taps = builtins.mapAttrs (_: path: toString path) config.nix-homebrew.taps;
        }
      else
        null;
  };
in
# Build the referenced Home Manager outputs together and keep them rooted while comparing.
pkgs.writeText "diff-inputs-${name}.json" (builtins.toJSON inputs)
