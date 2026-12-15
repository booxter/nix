{
  config,
  lib,
  outputs,
  pkgs,
  storageModel,
  ...
}:
let
  schema = builtins.fromJSON (builtins.readFile ./schema.json);
  converter = import ../../../lib/settings-schema.nix {
    inherit lib;
    description = "PinePods setting.";
  };
  # These endpoints replace the entire document. Require all fields in Nix.
  requiredSettings =
    model:
    lib.mapAttrs (
      _: field:
      lib.mkOption {
        type = converter.convert field;
        description = field.description or "PinePods ${model} setting.";
      }
    ) schema.components.schemas.${model}.properties;
  ai = schema.components.schemas.AiSettingsUpdate;
in
{
  imports = [
    ./ai.nix
    ./reconcile.nix
    ./assertions.nix
    ./auth.nix
    ./bootstrap.nix
    ./cache.nix
    ./container.nix
    ./database.nix
    ./network.nix
    ./storage.nix
    ./web.nix
  ];

  options.host.pinepods = lib.mkOption {
    type = lib.types.nullOr (
      lib.types.submodule {
        options = {
          subscriptions = {
            autoDownload = lib.mkEnableOption "automatic episode downloads";
            autoTranscribe = lib.mkEnableOption "automatic transcription";
            autoAdDetect = lib.mkEnableOption "automatic ad detection";
            adSkipAutoActivate = lib.mkEnableOption "ad skipping without manual approval";
          };
          settings.selfServiceEnabled = lib.mkOption {
            type = lib.types.bool;
            description = "Allow users to register their own PinePods accounts.";
          };
          settings.podping = requiredSettings "SetPodping";
          settings.ytDlp = requiredSettings "YtDlpSettingsUpdate";
          settings.downloadMetadata = requiredSettings "DownloadMetadataSettings";
          settings.downloadsEnabled = lib.mkOption {
            type = lib.types.bool;
            description = "Allow PinePods to download episodes on the server.";
          };
          settings.ai = lib.mkOption {
            type = converter.convert (
              ai
              // {
                # The model, transport and credential policy belong to the Ollama integration.
                properties = removeAttrs ai.properties [
                  "llm_model"
                  "llm_url"
                  "llm_backend"
                  "llm_api_key"
                  "clear_api_key"
                ];
              }
            );
            default = { };
            apply = converter.pruneNulls;
            description = "Additional AI settings. Omitted values are preserved.";
          };
          ollamaHost = lib.mkOption {
            type = lib.types.nonEmptyStr;
            description = "Host serving the ad-detection model through Ollama.";
          };
          adDetectionModel = lib.mkOption {
            type = lib.types.nonEmptyStr;
            description = "Ollama model used to identify advertisements.";
          };
        };
      }
    );
    default = null;
    description = "PinePods podcast server configuration.";
  };

  config._module.args.pinepodsModel = import ./model.nix {
    inherit
      config
      outputs
      pkgs
      storageModel
      ;
  };
}
