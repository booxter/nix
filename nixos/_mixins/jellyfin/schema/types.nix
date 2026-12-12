{ lib }:
let
  definitions = builtins.fromJSON (builtins.readFile ./settings.json);
  resources = builtins.fromJSON (builtins.readFile ../resources.json);
  schema = import ../../../../lib/settings-schema.nix {
    inherit lib definitions;
    description = "Jellyfin setting.";
  };
  model = name: schema.convert definitions.${name};
in
{
  inherit model;
  inherit (schema) pruneNulls;
  settings = lib.mkOption {
    type = schema.partialObject (
      lib.mapAttrs (
        _: resource:
        lib.mkOption {
          type = model resource.model;
          default = { };
        }
      ) resources
    );
    default = { };
    apply = schema.pruneNulls;
    description = "Jellyfin configuration fields to manage, using API names.";
  };
}
