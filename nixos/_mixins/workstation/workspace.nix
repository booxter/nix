{ config, pkgs, ... }:
let
  home = config.users.users.zoltar.home;
in
{
  imports = [ ./context.nix ];

  home-manager.users.zoltar = {
    imports = [ ../../../hm/_mixins/dev/agent-workspace.nix ];
    home.stateVersion = config.system.stateVersion;
    home.packages = with pkgs; [
      fd
      jq
      ripgrep
    ];
    programs.git = {
      enable = true;
      settings = {
        init.defaultBranch = "main";
        user = {
          name = "Zoltar";
          email = "zoltar@localhost";
        };
      };
    };
  };

  # Checkouts belong to the user. Activation only creates missing directories.
  systemd.tmpfiles.rules = [
    "d ${home}/src 0700 zoltar zoltar -"
    "d ${home}/scratch 0700 zoltar zoltar -"
  ];
}
