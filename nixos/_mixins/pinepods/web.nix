{
  config,
  lib,
  pinepodsModel,
  ...
}:
let
  inherit (pinepodsModel)
    cfg
    port
    apiUrl
    server
    ;
  service = config.host.web.services.pinepods;
  proxy = {
    proxyPass = apiUrl;
    recommendedProxySettings = false;
    extraConfig = ''
      proxy_set_header Host ${service.public.hostName};
      proxy_set_header X-Real-IP $http_x_real_ip;
      proxy_set_header X-Forwarded-For $http_x_forwarded_for;
      proxy_set_header X-Forwarded-Host ${service.public.hostName};
      proxy_set_header X-Forwarded-Proto https;
    '';
  };
in
{
  config = lib.mkIf (cfg != null) {
    services.nginx.enable = true;
    services.nginx.virtualHosts."pinepods.localhost" = {
      listen = [
        {
          addr = "127.0.0.1";
          inherit port;
        }
      ];
      root = "${server.web}/html";
      extraConfig = ''
        access_log off;
        client_max_body_size 0;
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
        "/api" = proxy;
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
    };

    host.web.services.pinepods = {
      upstream = "http://127.0.0.1:${toString port}";
      health.backend = {
        path = "/api/health";
        title = "PinePods API health";
      };
      internal = {
        recommendedProxySettings = false;
        locationExtraConfig = ''
          proxy_set_header Host ${service.public.hostName};
          proxy_set_header X-Real-IP $remote_addr;
          proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
          proxy_set_header X-Forwarded-Proto https;
          proxy_set_header X-Forwarded-Host ${service.public.hostName};
          proxy_set_header X-Forwarded-Server $hostname;
          proxy_read_timeout 300s;
          proxy_send_timeout 300s;
        '';
      };
    };
  };
}
