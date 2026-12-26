{ root }:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  package = pkgs.callPackage ./pkgs/radarr-movie-profiles { };
  radarr = config.services.radarr;
  command = lib.escapeShellArgs [
    (lib.getExe package)
    "--url"
    "http://127.0.0.1:${toString radarr.settings.server.port}/api/v3/"
    "--root"
    root
    "--api-key-file"
  ];
in
{
  # Profile IDs are available only after the quality profiles have been applied.
  systemd.services.radarr-config.serviceConfig.ExecStartPost = [ "${command} %d/api-key" ];
  environment.systemPackages = [
    (pkgs.writeShellScriptBin "radarr-movie-profiles-preview" ''
      exec ${command} ${lib.escapeShellArg radarr.declarative.apiKeyFile} --check
    '')
  ];
}
