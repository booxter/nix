{ lib, schema }:
let
  schemaType =
    node:
    if node ? enum then
      lib.types.enum node.enum
    else if node.type == "object" then
      lib.types.submodule {
        options = lib.mapAttrs (
          _: child:
          lib.mkOption {
            type = lib.types.nullOr (schemaType child);
            default = null;
            description = child.description or "Shelfmark setting. Null leaves it unmanaged.";
          }
        ) node.properties;
      }
    else if node.type == "array" then
      lib.types.listOf (schemaType node.items)
    else if node.type == "boolean" then
      lib.types.bool
    else if node.type == "number" then
      lib.types.addCheck lib.types.number (
        value: (!(node ? minimum) || value >= node.minimum) && (!(node ? maximum) || value <= node.maximum)
      )
    else if node.type == "string" then
      lib.types.addCheck lib.types.str (
        value: !(node ? maxLength) || builtins.stringLength value <= node.maxLength
      )
    else
      throw "Unsupported Shelfmark schema type: ${node.type}";

  # Shelfmark has no null settings. In Nix, null leaves an option unmanaged;
  # preserve other empty values and traverse table rows without dropping items.
  prune =
    value:
    if builtins.isAttrs value then
      lib.mapAttrs (_: prune) (lib.filterAttrs (_: child: child != null) value)
    else if builtins.isList value then
      map prune value
    else
      value;
in
{
  type = schemaType schema;
  default = { };
  apply = prune;
}
