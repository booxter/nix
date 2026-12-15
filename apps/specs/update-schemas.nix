{
  outputs,
  pkgs,
  system,
  ...
}:
let
  apps = outputs.apps.${system};
  updaters = builtins.filter (name: builtins.match "update-.+-schemas?" name != null) (
    builtins.attrNames apps
  );
in
{
  package = pkgs.writeShellApplication {
    name = "update-schemas";
    text = pkgs.lib.concatMapStringsSep "\n" (name: apps.${name}.program) updaters;
  };
  description = "Refresh all checked-in service settings schemas.";
}
