{ lib, schema }:
let
  inherit (lib) types;
  inherit (schema) definitions;
  converter = import ../../../../lib/settings-schema.nix {
    inherit lib definitions;
    description = "Servarr setting.";
  };
  settings = lib.filterAttrs (route: _: lib.hasPrefix "config/" route) schema.resources;
  resources = removeAttrs schema.resources (builtins.attrNames settings);

  resourceType =
    model:
    let
      inherit (definitions.${model}) properties;
      special =
        lib.optionalAttrs (properties ? implementation) {
          implementation = lib.mkOption { type = types.nonEmptyStr; };
          secretFiles = lib.mkOption {
            type = types.attrsOf (types.strMatching "^/.*");
            default = { };
          };
        }
        // lib.optionalAttrs (properties ? scores) {
          scores = lib.mkOption {
            type = types.nullOr (types.attrsOf types.int);
            default = null;
          };
        }
        // lib.optionalAttrs (properties ? specifications) {
          specifications = lib.mkOption {
            type = types.nullOr (types.attrsOf (converter.convert definitions.CustomFormatSpecificationSchema));
            default = null;
          };
        };
    in
    converter.partialObject ((lib.mapAttrs (_: converter.option) properties) // special);

  section =
    options:
    lib.mkOption {
      type = converter.partialObject options;
      default = { };
      apply = converter.pruneNulls;
    };
in
{
  settings = section (
    lib.mapAttrs' (
      route: model:
      lib.nameValuePair (lib.removePrefix "config/" route) (converter.option definitions.${model})
    ) settings
  );
  resources = section (
    lib.mapAttrs (
      _: model:
      lib.mkOption {
        type = types.nullOr (types.attrsOf (resourceType model));
        default = null;
      }
    ) resources
  );
}
