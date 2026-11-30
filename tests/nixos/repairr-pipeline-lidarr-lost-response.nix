{ pkgs, ... }:
import ./repairr-pipeline {
  inherit pkgs;
  scenario = "lidarr-lost-response";
}
