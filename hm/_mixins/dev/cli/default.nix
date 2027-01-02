{
  config,
  lib,
  pkgs,
  ...
}:
lib.mkIf config.host.hm.env.roles.developer {
  home.packages =
    (import ../portable.nix { inherit pkgs; }).cli
    ++ (with pkgs; [
      dive
      gitlab-ci-local
      (lima.override { withAdditionalGuestAgents = true; })
      trivy
    ]);
}
