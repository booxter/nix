{ lib, ... }:
{
  imports = [ ../../../nixos/_mixins/jellyfin/declarative.nix ];
  services.jellyfin.declarative = {
    enable = true;
    apiKeyFile = "/run/jellyfin-key";
    settings.system.PluginRepositories = [
      {
        Name = "Local builds";
        Url = "http://127.0.0.1:8181/manifest.json";
        Enabled = true;
      }
    ];
  };
  # Finish the setup wizard and obtain a token before the first run.
  systemd.services.jellyfin-config.wantedBy = lib.mkForce [ ];
  systemd.timers.jellyfin-config.wantedBy = lib.mkForce [ ];
}
