{ pkgs, ... }:
{
  package = (import ../package-updates { inherit pkgs; }).packages.update-rust-crates;
  description = "Update an in-tree Rust package's Cargo lockfile.";
}
