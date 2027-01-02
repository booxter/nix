{
  config,
  fleetInventory,
  lib,
  ...
}:
let
  telemetry = import ../../../inventory/telemetry.nix;
  hosts = lib.filterAttrs (_: host: host.realm == config.host.realm) fleetInventory.hosts;
  services = {
    loki = telemetry.loki // {
      producers = builtins.attrNames hosts;
    };
    inherit (telemetry) tempo;
  };
  # The fleet CA issues client leaves with a single CN. Renewals change the
  # serial and key but preserve this service-specific subject.
  access = name: service: ''
    map $ssl_client_s_dn $allow_${name} {
      default 0;
      ${lib.concatMapStringsSep "\n" (host: ''"CN=${name}.${host}" 1;'') service.producers}
    }
    limit_req_zone $ssl_client_s_dn zone=${name}_writers:1m rate=10r/s;
  '';
  listener =
    name: service:
    let
      existing = config.services.nginx.virtualHosts."internal-https-${name}";
    in
    lib.nameValuePair "ingest-${name}" {
      inherit (existing) serverName sslCertificate sslCertificateKey;
      onlySSL = true;
      listen = [
        {
          addr = "0.0.0.0";
          inherit (service) port;
          ssl = true;
        }
      ];
      extraConfig = ''
        ssl_client_certificate ${config.host.pki.authority.rootCaCertificate};
        ssl_verify_client on;
        client_max_body_size 4m;
        access_log off;
      '';
      locations."/".return = "404";
      locations."= ${service.path}" = {
        proxyPass = config.host.web.services.${name}.upstream + service.path;
        extraConfig = ''
          if ($allow_${name} = 0) { return 403; }
          if ($request_method != POST) { return 405; }
          if ($request_uri != "${service.path}") { return 404; }
          limit_req zone=${name}_writers burst=40 nodelay;
          limit_req_status 429;
        '';
      };
    };
in
{
  config = lib.mkIf (config.host.observability.server != null) {
    networking.firewall.allowedTCPPorts = map (service: service.port) (builtins.attrValues services);
    services.nginx = {
      appendHttpConfig = lib.concatStringsSep "\n" (lib.mapAttrsToList access services);
      virtualHosts = lib.mapAttrs' listener services;
    };
  };
}
