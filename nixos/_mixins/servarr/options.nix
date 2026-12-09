{
  name,
  extraOptions ? { },
}:
{ lib, ... }:
{
  options.host.${name} = lib.mkOption {
    type = lib.types.nullOr (
      lib.types.submodule {
        options = {
          stateDir = lib.mkOption {
            type = lib.types.strMatching "^/.+";
            default = "/var/lib/${name}";
          };
          tracing.enable = lib.mkEnableOption "OpenTelemetry HTTP tracing for ${name}";
        }
        // extraOptions;
      }
    );
    default = null;
    description = "${name} service configuration.";
  };
}
