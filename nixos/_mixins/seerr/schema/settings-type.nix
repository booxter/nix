{
  lib,
  schema,
  resources,
}:

let
  inherit (lib) types;

  resolve =
    node:
    if node ? "$ref" then
      resolve schema.definitions.${lib.removePrefix "#/definitions/" node."$ref"}
    else
      node;

  partialObject = properties: types.submodule { options = properties; };

  # Null defaults mark omitted settings. Preserve explicit empty objects and
  # lists: they can be meaningful declarations to the reconciler.
  pruneNulls =
    value:
    if builtins.isAttrs value then
      lib.mapAttrs (_: pruneNulls) (lib.filterAttrs (_: field: field != null) value)
    else if builtins.isList value then
      map pruneNulls value
    else
      value;

  option =
    node:
    lib.mkOption {
      type = types.nullOr (convert node);
      default = null;
      description = node.description or "Seerr setting.";
    };

  convert =
    original:
    let
      node = resolve original;
    in
    if node ? enum then
      types.enum node.enum
    else if node.type or null == "object" then
      if node ? properties then
        partialObject (lib.mapAttrs (_: option) node.properties)
      else if builtins.isAttrs (node.additionalProperties or false) then
        types.attrsOf (convert node.additionalProperties)
      else
        types.attrsOf types.anything
    else if node.type or null == "array" then
      types.listOf (convert node.items)
    else if node.type or null == "string" then
      types.str
    else if node.type or null == "boolean" then
      types.bool
    else if node.type or null == "number" then
      types.number
    else if node == { } then
      types.anything
    else
      throw "Unsupported Seerr settings schema: ${builtins.toJSON node}";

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
