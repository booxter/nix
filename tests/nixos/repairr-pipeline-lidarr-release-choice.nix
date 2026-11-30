{ pkgs, ... }:
import ./repairr-pipeline {
  inherit pkgs;
  scenario = "lidarr-release-choice";
}
