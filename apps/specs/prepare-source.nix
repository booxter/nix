{ inputs, system, ... }:
let
  # This app must build before any patched inputs are available.
  pkgs = inputs.nixpkgs.legacyPackages.${system};
in
{
  package = pkgs.callPackage ../prepare-source {
    pythonRuffCheckHook = pkgs.callPackage ../../pkgs/python-ruff-check-hook { };
  };
  description = "Prepare a checkout or a pinned flake source for evaluation.";
}
