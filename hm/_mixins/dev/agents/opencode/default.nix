{
  config,
  inputs,
  lib,
  osConfig,
  ...
}:
let
  shared = import ../shared.nix {
    inherit
      config
      inputs
      lib
      osConfig
      ;
  };
in
{
  programs.opencode =
    lib.mkIf (config.host.hm.env.roles.developer && config.host.hm.dev.opencode.enable)
      {
        enable = true;
        context = shared.workstationContext;
        inherit (shared) skills;

        settings = {
          update = "disable";
          model = "deepseek/deepseek-flash";
          providers.deepseek.settings.apiKey = "{file:${osConfig.sops.secrets.deepseekApiKey.path}}";
        };
      };
}
