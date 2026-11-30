{ pkgs, ... }:
{
  package = (import ../package-updates { inherit pkgs; }).packages.plan-package-updates;
  description = "Plan scheduled package, Go, Rust, and OCI updates.";
}
