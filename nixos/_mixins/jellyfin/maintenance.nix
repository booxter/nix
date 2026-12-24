{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.host.jellyfin;
  tools = pkgs.callPackage ./packages/tools { };
  checkIdle = [
    (lib.getExe' tools "check-jellyfin-idle")
    "--task"
    "LanguageTagsSetsRefreshLibraryTask"
    "--url"
    "http://127.0.0.1:8096"
    "--api-key-file"
    config.sops.secrets."jellyfin/apiKey".path
  ];
in
{
  config = lib.mkIf (cfg != null) {
    host.maintenance.guards.jellyfin = checkIdle;
  };
}
