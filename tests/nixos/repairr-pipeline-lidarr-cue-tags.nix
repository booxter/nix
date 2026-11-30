{ pkgs, ... }:
import ./repairr-pipeline {
  inherit pkgs;
  scenario = "lidarr-cue-tags";
}
