{
  lib,
  pinepodsModel,
  webModel,
  ...
}:
let
  inherit (pinepodsModel)
    cfg
    apiUrl
    server
    ;
  service = webModel.normalizedInternalServices.pinepods;
  vhosts = [ "internal-https-${service.internal.endpointName}" ] ++ service.internal.publicAliases;
  proxy = {
    proxyPass = apiUrl;
    recommendedProxySettings = false;
    extraConfig = ''
      proxy_set_header Host ${service.public.hostName};
      proxy_set_header X-Real-IP $remote_addr;
      proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
      proxy_set_header X-Forwarded-Host ${service.public.hostName};
      proxy_set_header X-Forwarded-Proto $scheme;
      proxy_set_header X-Forwarded-Server $hostname;
    '';
  };
in
{
  config = lib.mkIf (cfg != null) {
    host.web.services.pinepods = {
      upstream = apiUrl;
      health.backend = {
        path = "/api/health";
        title = "PinePods API health";
      };
      internal = {
        path = "/api";
        inherit (proxy) recommendedProxySettings;
        locationExtraConfig = proxy.extraConfig;
      };
    };

    services.nginx.virtualHosts = lib.genAttrs vhosts (_: {
      root = "${server.web}/html";
      extraConfig = ''
        access_log off;
        gzip_static on;
        gzip_proxied any;
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
        include ${server.web}/csp.conf;
        add_header Access-Control-Allow-Origin "*" always;
        add_header Access-Control-Allow-Methods "GET, POST, OPTIONS, DELETE, PUT" always;
        add_header Access-Control-Allow-Headers "DNT,User-Agent,X-Requested-With,If-Modified-Since,Cache-Control,Content-Type,Range,Api-Key,Authorization" always;
        add_header Access-Control-Expose-Headers "Content-Length,Content-Range" always;
        if ($request_method = OPTIONS) { return 204; }
      '';
      locations = {
        "/".tryFiles = "$uri $uri/ /index.html";
        "= /index.html".extraConfig = "expires -1;";
        "/api/gpodder" = proxy // {
          extraConfig = proxy.extraConfig + ''
            proxy_read_timeout 1800s;
            proxy_send_timeout 1800s;
          '';
        };
        "~ ^/(auth|subscriptions|devices|updates|episodes|settings|lists|favorites|sync-devices|search|suggestions|toplist|tag|tags|data)/" =
          proxy;
        "/ws/api/" = proxy // {
          proxyWebsockets = true;
          extraConfig = proxy.extraConfig + ''
            proxy_read_timeout 86400s;
            proxy_send_timeout 86400s;
          '';
        };
        "/rss/" = proxy // {
          extraConfig = proxy.extraConfig + ''
            rewrite ^/rss/(\d+)(?:/(\d+))?$ /api/feed/$1$2 break;
            proxy_set_header Api-Key $arg_api_key;
          '';
        };
      };
    });
  };
}
