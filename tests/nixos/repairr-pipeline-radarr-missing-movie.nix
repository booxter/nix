{ pkgs, ... }:
import ./repairr-pipeline {
  inherit pkgs;
  scenario = "radarr-missing-movie";
}
