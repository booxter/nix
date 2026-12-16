{ pkgs }:
let
  inherit (pkgs) lib;
  inventory = builtins.fromJSON (builtins.readFile ./settings-schemas.json);
  schema =
    service: entry:
    let
      inherit (entry) description;
      files =
        entry.files or (map (app: "nixos/_mixins/${service}/schema/${app}.json") (
          builtins.attrNames entry.apiVersions
        ));
      directory = ../nixos/_mixins + "/${service}";
      generator = if builtins.pathExists (directory + "/schema.nix") then "schema.nix" else "schema";
      generated = pkgs.callPackage (directory + "/${generator}") (
        lib.optionalAttrs (entry ? apiVersions) { inherit (entry) apiVersions; }
      );
      name = "${service}-schema" + lib.optionalString (service == "servarr") "s";
      source =
        file:
        if service == "servarr" || service == "shelfmark" then
          "${generated}/${baseNameOf file}"
        else
          generated;
      check =
        if service == "jellyfin" then
          pkgs.callPackage (directory + "/schema/check.nix") { }
        else if service == "seerr" then
          generated.tests.freshness
        else
          pkgs.runCommand "${name}-current" { } ''
            ${lib.concatMapStringsSep "\n" (file: "diff -u ${../. + "/${file}"} ${source file}") files}
            touch "$out"
          '';
      package = pkgs.writeShellApplication {
        name = "update-${name}";
        runtimeInputs = [
          pkgs.coreutils
          pkgs.git
        ];
        text = ''
          root=$(git rev-parse --show-toplevel)
          ${lib.concatMapStringsSep "\n" (file: ''
            install -m 0644 ${source file} "$root/${file}"
          '') files}
        '';
      };
    in
    lib.nameValuePair name {
      inherit check;
      app = { inherit package description; };
    };
  schemas = lib.mapAttrs' schema inventory;
  updates = lib.mapAttrs' (name: entry: lib.nameValuePair "update-${name}" entry.app) schemas;
in
{
  checks = lib.mapAttrs (_: entry: entry.check) schemas;
  apps = updates // {
    update-schemas = {
      description = "Refresh all checked-in service settings schemas.";
      package = pkgs.writeShellApplication {
        name = "update-schemas";
        text = lib.concatStringsSep "\n" (
          lib.mapAttrsToList (name: app: "${app.package}/bin/${name}") updates
        );
      };
    };
  };
}
