{ config, ... }:
{
  services.grafana = {
    settings.feature_toggles = {
      kubernetesServiceAccountsApi = true;
      kubernetesServiceAccountTokensApi = true;
    };
    apinix = {
      enable = true;
      hostHeader = config.services.grafana.settings.server.domain;
      resources.serviceAccounts.zoltar-home = {
        role = "Viewer";
        disabled = false;
        tokens.mcp = { };
      };
    };
  };

  systemd.services.grafana-mcp = {
    requires = [ "apinix-grafana.service" ];
    after = [ "apinix-grafana.service" ];
    serviceConfig.LoadCredential = [
      "grafana-service-token:/var/lib/apinix-grafana/keys/default.zoltar-home.mcp"
    ];
  };
}
