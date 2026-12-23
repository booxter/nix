{
  lib,
  pkgs,
  plainPkgs,
  system,
  ...
}:
let
  sharedPackages = import ../pkgs plainPkgs;
  jellyfinPlugins = import ../nixos/beast/pkgs/jellyfin-plugins { inherit pkgs; };
in
lib.optionalAttrs (lib.hasSuffix "-darwin" system) {
  cpulimit = plainPkgs.callPackage ../darwin/_mixins/audiomxd/pkgs/cpulimit { };
  ismc = plainPkgs.callPackage ../darwin/_mixins/thermal-accounting/pkgs/ismc { };
  sketchybar-tools = plainPkgs.callPackage ../hm/_mixins/gui/sketchybar/pkgs/sketchybar-tools { };
}
// lib.optionalAttrs (lib.hasSuffix "-linux" system) {
  inherit (sharedPackages)
    aiosqlitepool
    firefox-devtools-mcp
    oomd
    opentelemetry-dotnet-instrumentation
    ;
  ebook-converter-cli = plainPkgs.callPackage ../nixos/_mixins/shelfmark/ebook-converter/cli {
    inherit (pkgs) nix-update-script;
  };
  inherit (pkgs) houndarr repairr;
  grafana-dashboards =
    plainPkgs.callPackage ../nixos/_mixins/observability/grafana/dashboard-generator/package.nix
      { };
  lan-wan-exporter =
    plainPkgs.callPackage ../nixos/_mixins/lan-wan-accounting/pkgs/lan-wan-exporter
      { };
  qosctl = plainPkgs.callPackage ../nixos/_mixins/qos/pkgs/qosctl { };
  seerr-tools = (plainPkgs.callPackage ../nixos/_mixins/seerr/tools { }).package;
  ts-json-schema-generator = plainPkgs.callPackage ../nixos/_mixins/seerr/schema/generator.nix { };
  vpn-namespace-bridge-access = plainPkgs.callPackage ../nixos/_mixins/vpn/pkgs/bridge-access { };
  inherit (import ../hm/_mixins/dev/nvidia/pkgs { pkgs = plainPkgs; }) nico-cli;
  paperless-llm-ocr =
    plainPkgs.paperless-ngx.python.pkgs.callPackage ../nixos/_mixins/paperless/pkgs/paperless-llm-ocr
      { };
  pinepods = plainPkgs.callPackage ../nixos/_mixins/pinepods/server { };
  prometheus-paperless-exporter =
    plainPkgs.callPackage ../nixos/_mixins/paperless/pkgs/prometheus-paperless-exporter
      { };
  watchstate = plainPkgs.callPackage ../nixos/_mixins/watchstate/packages/server { };
}
// lib.optionalAttrs (lib.hasSuffix "-linux" system) (
  lib.mapAttrs' (
    name: plugin:
    lib.nameValuePair "jellyfin-plugin-${name}" (
      # Track upstream releases independently of our assembly revision.
      plugin.overrideAttrs {
        version = plugin.upstreamVersion;
        __intentionallyOverridingVersion = true;
      }
    )
  ) jellyfinPlugins
)
