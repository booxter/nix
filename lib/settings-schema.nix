{
  lib,
  definitions ? { },
  description,
}:
let
  inherit (lib) types;

  resolve =
    node:
    if node ? "$ref" then
      resolve definitions.${lib.removePrefix "#/definitions/" node."$ref"}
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
      description = node.description or description;
    };

  convert =
    original:
    let
      node = resolve original;
      kind = node.type or null;
    in
    if node ? enum then
      types.enum node.enum
    else if node ? anyOf then
      types.oneOf (map convert node.anyOf)
    else if builtins.isList kind && builtins.elem "null" kind then
      types.nullOr (
        types.oneOf (map (type: convert (node // { inherit type; })) (lib.remove "null" kind))
      )
    else if kind == "object" then
      if node ? properties then
        partialObject (lib.mapAttrs (_: option) node.properties)
      else if builtins.isAttrs (node.additionalProperties or false) then
        types.attrsOf (convert node.additionalProperties)
      else
        types.attrsOf types.anything
    else if kind == "array" then
      types.listOf (convert node.items)
    else if kind == "string" then
      types.addCheck types.str (
        value: !(node ? maxLength) || builtins.stringLength value <= node.maxLength
      )
    else if kind == "boolean" then
      types.bool
    else if kind == "number" || kind == "integer" then
      types.addCheck (if kind == "integer" then types.int else types.number) (
        value: (!(node ? minimum) || value >= node.minimum) && (!(node ? maximum) || value <= node.maximum)
      )
    else if node == { } then
      types.anything
    else
      throw "Unsupported settings schema: ${builtins.toJSON node}";

in
{
  inherit
    convert
    option
    partialObject
    pruneNulls
    resolve
    ;
}
