{ config, pkgs, ... }:
{
  users.knownUsers = [ "kasia" ];
  users.users.kasia = {
    uid = 502;
    description = "Kasia";
    home = "/Users/kasia";
    createHome = true;
    isHidden = false;
    shell = pkgs.zsh;
  };

  system.tmpfiles.settings.kasia.${config.users.users.kasia.home}.d = {
    user = "kasia";
    group = "staff";
    mode = "0700";
  };

  home-manager.users.kasia = {
    imports = [ ../../hm/_mixins/dev/agents/mcp-options.nix ];
    home.packages = [ pkgs.chatgpt ];
    programs.codex.enable = true;
    programs.zsh.enable = true;
  };

  host.remote-control.server.vnc.additionalUsers = [ "kasia" ];
}
