{ inputs, pkgs, ... }:
let
  fixture =
    localRevision:
    import ./jellyfin-plugin-updates/package.nix {
      inherit pkgs localRevision;
      inherit (pkgs) jellyfin;
    };
  original = fixture 1;
  pluginId = pkgs.lib.replaceStrings [ "-" ] [ "" ] original.pluginId;
  updated = fixture 2;
  buildCatalogue = pkgs.callPackage ../../nixos/beast/pkgs/jellyfin-plugins/catalogue.nix { };
  catalogue = plugin: buildCatalogue { plugins = [ plugin ]; };
  originalCatalogue = catalogue original;
  updatedCatalogue = catalogue updated;
  incompatibleCatalogue = catalogue (
    updated
    // {
      version = "99.0.0.0";
      targetAbi = "99.0.0.0";
    }
  );
  badChecksumCatalogue =
    pkgs.runCommand "jellyfin-bad-checksum-catalogue" { nativeBuildInputs = [ pkgs.jq ]; }
      ''
        mkdir -p "$out"
        cp -r ${updatedCatalogue}/${updated.pname} "$out/"
        jq '.[0].versions[0].checksum = "00000000000000000000000000000000"' \
          ${updatedCatalogue}/manifest.json > "$out/manifest.json"
      '';
in
pkgs.testers.runNixOSTest {
  name = "jellyfin-plugin-updates";
  node.specialArgs = { inherit inputs; };
  containers.machine = {
    services.jellyfin = {
      enable = true;
      package = pkgs.jellyfin;
    };
    services.nginx.virtualHosts.jellyfin-plugins.root = pkgs.lib.mkForce "/run/catalogue";
    imports = [ ./lib/jellyfin-config.nix ];
    services.jellyfin.apinix.resources.plugins.${pluginId} = {
      name = original.pluginName;
      configurationFile = toString (
        (pkgs.formats.json { }).generate "fixture.json" {
          ManagedSetting = "declarative";
        }
      );
    };
    environment.systemPackages = [ pkgs.curl ];
  };
  testScript = ''
    ORIGINAL_CATALOGUE = ${builtins.toJSON (toString originalCatalogue)}
    UPDATED_CATALOGUE = ${builtins.toJSON (toString updatedCatalogue)}
    INCOMPATIBLE_CATALOGUE = ${builtins.toJSON (toString incompatibleCatalogue)}
    BAD_CHECKSUM_CATALOGUE = ${builtins.toJSON (toString badChecksumCatalogue)}
    ORIGINAL_VERSION = ${builtins.toJSON original.version}
    UPDATED_VERSION = ${builtins.toJSON updated.version}
    PLUGIN_ID = ${builtins.toJSON original.pluginId}
  ''
  + builtins.readFile ./lib/jellyfin.py
  + builtins.readFile ./jellyfin-plugin-updates/test.py;
}
