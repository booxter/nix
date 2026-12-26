{ inputs, lib, ... }:
{
  imports = [
    inputs.apinix.nixosModules.default
    ../../../nixos/beast/jellyfin/catalogue.nix
  ];
  services.jellyfin.apinix = {
    enable = true;
    apiKeyFile = "/run/jellyfin-key";
  };
  # Finish the setup wizard and obtain a token before the first run.
  systemd.services.apinix-jellyfin.wantedBy = lib.mkForce [ ];
}
