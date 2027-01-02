{
  config,
  lib,
  osConfig,
  pkgs,
  ...
}:
let
  nixPkgs = import ./pkgs { inherit pkgs; };
  nixpkgsBuilders = osConfig.host.nix.nixpkgs.builders;
  nixpkgsLocalBuilders = osConfig.host.nix.nixpkgs.local-builders;
  nb = nixPkgs.nb.override {
    builders = nixpkgsBuilders;
    localBuilders = nixpkgsLocalBuilders;
  };
  nr = nixPkgs.nr.override {
    builders = nixpkgsBuilders;
    localBuilders = nixpkgsLocalBuilders;
    remoteHost = "frame";
    reviewDirectory = "${config.home.homeDirectory}/src/nixpkgs";
  };
in
lib.mkIf config.host.hm.env.roles.developer {
  home.packages =
    (import ../portable.nix { inherit pkgs; }).nix
    ++ (with pkgs; [
      hydra-check
      nb
      nh
      nix-init
      nixpkgs-reviewFull
      nr
      tack
    ]);
}
