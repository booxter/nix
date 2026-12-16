{ pkgs }:
let
  mixins = ../nixos/_mixins;
  single =
    service: source:
    let
      destination = "nixos/_mixins/${service}/schema.json";
    in
    {
      update = pkgs.writeShellApplication {
        name = "update-${service}-schema";
        runtimeInputs = [
          pkgs.coreutils
          pkgs.git
        ];
        text = ''
          install -m 0644 ${source} "$(git rev-parse --show-toplevel)/${destination}"
        '';
      };
      check = pkgs.runCommand "${service}-schema-current" { } ''
        diff -u ${../. + "/${destination}"} ${source}
        touch "$out"
      '';
    };
  standard = service: single service (pkgs.callPackage (mixins + "/${service}/schema.nix") { });
in
pkgs.lib.genAttrs [ "aurral" "bazarr" "houndarr" "pinepods" ] standard
// {
  audiobookshelf = single "audiobookshelf" (
    pkgs.callPackage ../nixos/_mixins/audiobookshelf/schema { }
  );
  shelfmark = single "shelfmark" "${
    pkgs.callPackage ../nixos/_mixins/shelfmark/schema.nix { }
  }/schema.json";
}
