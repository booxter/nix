{
  hostName,
  port,
  upstream,
}:
{
  serverName = hostName;
  onlySSL = true;
  listen = [
    {
      addr = "0.0.0.0";
      inherit port;
      ssl = true;
    }
  ];
  extraConfig = ''
    if ($host != "${hostName}") { return 404; }
  '';
  locations."/".return = "404";
  locations."/github/" = {
    # Forward the normalized path so the upstream sees the same cache as nginx.
    proxyPass = "${upstream}/github/";
    extraConfig = ''
      limit_except GET HEAD {
        deny all;
      }
      proxy_buffering off;
      proxy_read_timeout 3600s;
    '';
  };
}
