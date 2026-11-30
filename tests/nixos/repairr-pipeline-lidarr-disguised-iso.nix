{ pkgs, ... }:
import ./repairr-pipeline {
  inherit pkgs;
  scenario = "lidarr-disguised-iso";
}
