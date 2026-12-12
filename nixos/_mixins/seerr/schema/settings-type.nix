{
  lib,
  schema,
  resources,
}:

let
  inherit (lib) types;
  inherit
    (import ../../../../lib/settings-schema.nix {
      inherit lib;
      inherit (schema) definitions;
      description = "Seerr setting.";
    })
    convert
    partialObject
    pruneNulls
    resolve
    ;

  removePath =
    node: path:
    let
      resolved = resolve node;
      name = builtins.head path;
      rest = builtins.tail path;
    in
    if rest == [ ] then
      resolved // { properties = builtins.removeAttrs resolved.properties [ name ]; }
    else
      resolved
      // {
        properties = resolved.properties // {
          ${name} = removePath resolved.properties.${name} rest;
        };
      };

  resourceType =
    resource:
    let
      model =
        if resource.model == "jobs" then
          schema.definitions.AllSettings.properties.jobs
        else
          schema.definitions.${resource.model};
      keyed = resource ? key && resource.model != "jobs";
      exclusions =
        (resource.exclude or [ ]) ++ (resource.secrets or [ ]) ++ lib.optional keyed resource.key;
      filtered = lib.foldl' (node: path: removePath node (lib.splitString "." path)) model exclusions;
      selected =
        if resource ? fields then
          filtered
          // {
            properties = lib.getAttrs resource.fields filtered.properties;
          }
        else
          filtered;
      valueType = convert selected;
    in
    if keyed then types.attrsOf valueType else valueType;
in
{
  type = partialObject (
    lib.mapAttrs (
      _: resource:
      lib.mkOption {
        type = types.nullOr (resourceType resource);
        default = null;
        description = "Declarative Seerr settings.";
      }
    ) resources
  );
  default = { };
  apply = pruneNulls;
}
