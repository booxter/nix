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

  # The full privacy metadata only exists at runtime. Catch common credential
  # names before a plaintext value can reach the store.
  publicFields =
    fields:
    let
      private =
        field:
        builtins.elem (lib.toLower field) [
          "apikey"
          "password"
          "passkey"
          "token"
          "accesstoken"
          "refreshtoken"
          "cookie"
          "clientsecret"
        ];
    in
    if fields != null && lib.any private (builtins.attrNames fields) then
      throw "Use secretFiles for Servarr provider credentials."
    else
      fields;

  resourceType =
    model:
    let
      inherit (definitions.${model}) properties;
      special =
        lib.optionalAttrs (properties ? implementation) {
          implementation = lib.mkOption { type = types.nonEmptyStr; };
          fields = lib.mkOption {
            type = types.nullOr (types.attrsOf types.anything);
            default = null;
            apply = publicFields;
            description = "Public provider settings by field name. Use secretFiles for credentials.";
          };
          secretFiles = lib.mkOption {
            type = types.attrsOf (types.strMatching "^/.*");
            default = { };
          };
        }
        // lib.optionalAttrs (properties ? tags) {
          tagNames = converter.option {
            type = "array";
            items.type = "string";
          };
        }
        // lib.optionalAttrs (properties ? qualityProfileId) {
          qualityProfile = converter.option { type = "string"; };
        }
        // lib.optionalAttrs (properties ? scores) {
          cutoff = converter.option { type = "string"; };
          items = lib.mkOption {
            type = types.nullOr (
              types.listOf (
                types.submodule {
                  options = {
                    name = lib.mkOption { type = types.nonEmptyStr; };
                    allowed = lib.mkOption { type = types.bool; };
                  };
                }
              )
            );
            default = null;
          };
          scores = lib.mkOption {
            type = types.nullOr (types.attrsOf types.int);
            default = null;
          };
        }
        // lib.optionalAttrs (properties ? scores && properties ? language) {
          language = converter.option { type = "string"; };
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
