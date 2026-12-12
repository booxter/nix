{ pkgs, ... }:
let
  url = "http://127.0.0.1:8181";
  plugins = import ../pkgs/jellyfin-plugins { inherit pkgs; };
  catalogue = pkgs.callPackage ../pkgs/jellyfin-plugins/catalogue.nix { } {
    inherit url;
    plugins = builtins.attrValues plugins;
  };
in
{
  services.nginx = {
    enable = true;
    virtualHosts.jellyfin-plugins = {
      # Only Jellyfin on this machine needs access to the repository.
      listen = [
        {
          addr = "127.0.0.1";
          port = 8181;
        }
      ];
      root = catalogue;
    };
  };

  services.jellyfin.declarative.settings.system.PluginRepositories = [
    {
      Name = "Local builds";
      Url = "${url}/manifest.json";
      Enabled = true;
    }
  ];

  systemd.services.jellyfin-config = {
    requires = [ "nginx.service" ];
    after = [ "nginx.service" ];
  };
}
