{ name }:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.host.${name};
  agent = pkgs.opentelemetry-dotnet-instrumentation;
  paths = import ../observability/tempo/paths.nix;
in
{
  config = lib.mkIf (cfg != null && cfg.tracing.enable) {
    host.observability.tracing = {
      enable = true;
      http.enable = true;
    };

    systemd.services.${name}.environment = {
      OTEL_DOTNET_AUTO_HOME = "${agent}";
      DOTNET_STARTUP_HOOKS = "${agent}/net/OpenTelemetry.AutoInstrumentation.StartupHook.dll";
      # Arr registers DI types using AssemblyLoadContext.Default. Isolating its
      # entry point gives ASP.NET different type identities from those registrations.
      OTEL_DOTNET_AUTO_REDIRECT_ENABLED = "false";
      # Select one DiagnosticSource version before the application starts, so
      # the agent and framework share their activity/listener registry.
      DOTNET_ADDITIONAL_DEPS = "${agent}/AdditionalDeps";
      DOTNET_SHARED_STORE = "${agent}/store";
      OTEL_SERVICE_NAME = name;
      OTEL_EXPORTER_OTLP_ENDPOINT = "http://${paths.httpEndpoint}";
      OTEL_EXPORTER_OTLP_PROTOCOL = "http/protobuf";
      OTEL_TRACES_EXPORTER = "otlp";

      # Only HTTP spans are needed to distinguish local work from upstream waits.
      OTEL_DOTNET_AUTO_TRACES_INSTRUMENTATION_ENABLED = "false";
      OTEL_DOTNET_AUTO_TRACES_ASPNETCORE_INSTRUMENTATION_ENABLED = "true";
      OTEL_DOTNET_AUTO_TRACES_HTTPCLIENT_INSTRUMENTATION_ENABLED = "true";
      OTEL_DOTNET_AUTO_METRICS_ENABLED = "false";
      OTEL_DOTNET_AUTO_LOGS_ENABLED = "false";
      OTEL_METRICS_EXPORTER = "none";
      OTEL_LOGS_EXPORTER = "none";
      OTEL_DOTNET_AUTO_LOGGER = "console";
      OTEL_LOG_LEVEL = "warn";
    };
  };
}
