{ lib, ... }:
{
  imports = [
    ../../../nixos/_mixins/jellyfin/declarative.nix
    ../../../nixos/beast/jellyfin/catalogue.nix
  ];
  services.jellyfin.declarative = {
    enable = true;
    apiKeyFile = "/run/jellyfin-key";
  };
  # Finish the setup wizard and obtain a token before the first run.
  systemd.services.jellyfin-config.wantedBy = lib.mkForce [ ];
  systemd.timers.jellyfin-config.wantedBy = lib.mkForce [ ];
}
