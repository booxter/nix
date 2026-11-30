{ pkgs, ... }:
import ./repairr-dvd {
  inherit pkgs;
  sourceFormat = "directory";
}
