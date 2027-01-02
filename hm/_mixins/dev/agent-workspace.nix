{ pkgs, ... }:
let
  portable = import ./portable.nix { inherit pkgs; };
in
{
  home.packages = portable.cli ++ portable.nix;
  home.file."AGENTS.md".text = portable.context;
}
