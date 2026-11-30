{ pkgs, ... }:
import ./repairr-pipeline {
  inherit pkgs;
  scenario = "radarr-file-choice";
}
