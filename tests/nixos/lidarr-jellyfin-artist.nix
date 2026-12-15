{ pkgs, ... }:
import ./lidarr-jellyfin.nix {
  inherit pkgs;
  populated = true;
}
