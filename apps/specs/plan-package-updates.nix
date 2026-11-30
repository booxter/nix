{ pkgs, ... }:
{
  package = (import ../package-updates { inherit pkgs; }).packages.plan-package-updates;
  description = "Plan scheduled package, Go, and OCI updates.";
}
