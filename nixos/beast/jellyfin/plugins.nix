{
  config,
  lib,
  pkgs,
  ...
}:
let
  model = import ./model.nix { inherit config lib; };
  registry = import ./plugin-registry.nix;
  requiredPlugins = model.requiredPlugins ++ [
    "language-tags"
    "polyglot"
  ];
  enabledPlugins = lib.filterAttrs (plugin: _: builtins.elem plugin requiredPlugins) registry.plugins;
  unknownPlugins = builtins.filter (
    plugin: !builtins.hasAttr plugin registry.plugins
  ) requiredPlugins;
in
{
  assertions = [
    {
      assertion = unknownPlugins == [ ];
      message = "Jellyfin requires unknown plugins: ${lib.concatStringsSep ", " unknownPlugins}";
    }
  ];

  services.jellyfin.apinix.resources.plugins = lib.mapAttrs' (
    _: plugin:
    lib.nameValuePair (lib.replaceStrings [ "-" ] [ "" ] plugin.id) (
      {
        inherit (plugin) name;
      }
      // lib.optionalAttrs (plugin ? configuration) {
        configurationFile = toString ((pkgs.formats.json { }).generate "plugin.json" plugin.configuration);
      }
    )
  ) enabledPlugins;
}
