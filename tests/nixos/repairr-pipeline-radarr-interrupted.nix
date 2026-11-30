{ pkgs, ... }:
import ./repairr-pipeline {
  inherit pkgs;
  scenario = "radarr-interrupted";
}
