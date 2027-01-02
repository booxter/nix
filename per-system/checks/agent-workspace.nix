{ inputs, pkgs }:
let
  profile = inputs.home-manager.lib.homeManagerConfiguration {
    inherit pkgs;
    modules = [
      ../../hm/_mixins/dev/agent-workspace.nix
      {
        home = {
          username = "agent";
          homeDirectory = "/home/agent";
          stateVersion = "25.11";
        };
      }
    ];
  };
in
pkgs.runCommand "agent-workspace" { } ''
  home=${profile.config.home-files}
  bin=${profile.config.home.path}/bin
  cmp "$home/AGENTS.md" ${../../hm/_mixins/dev/agents/context.md}
  "$bin/tokei" --version
  "$bin/nix-tree" --version
  test ! -e "$bin/codex"
  test ! -e "$home/.codex"
  test ! -e "$home/.ssh"
  test ! -e "$home/.netrc"
  touch "$out"
''
