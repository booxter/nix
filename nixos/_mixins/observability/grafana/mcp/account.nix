{ apiKeyFile, hostHeader }:
{
  services.grafana = {
    settings.feature_toggles = {
      kubernetesServiceAccountsApi = true;
      kubernetesServiceAccountTokensApi = true;
    };
    apinix = {
      inherit apiKeyFile hostHeader;
      enable = true;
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
