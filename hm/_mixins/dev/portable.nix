{ pkgs }:
{
  context = builtins.readFile ./agents/context.md;

  cli = with pkgs; [
    devenv
    pre-commit
    tokei
  ];

  nix = with pkgs; [
    nix-output-monitor
    nix-search-cli
    nix-tree
    nurl
  ];
}
