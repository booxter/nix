# Retain only models used by our clients. PinePods also ships hundreds of
# unrelated models for playback, playlists and other user-facing features.
if .info.version != $tag then error("PinePods OpenAPI version differs from the release") else . end |
. as $spec |
[
  "CreateFirstAdminRequest", "CreateFirstAdminResponse", "SelfServiceStatusResponse",
  "LoginResponse", "CreateApiKeyRequest", "GetUserResponse", "UserDetails",
  "AiSettingsUpdate", "PodcastListResponse", "PodcastResponse",
  "SetPodping", "DownloadMetadataSettings", "YtDlpSettingsUpdate",
  "AutoDownloadRequest", "AutoDownloadStatusRequest", "AutoDownloadStatusResponse",
  "AdSkipAutoActivateRequest", "AutoTranscribeRequest", "AutoAdDetectRequest"
] as $models |
{
  openapi,
  info: {title: .info.title, version: .info.version},
  paths: {},
  components: {
    schemas: (reduce $models[] as $name ({};
      .[$name] = ($spec.components.schemas[$name] // error("Missing PinePods model: \($name)"))
    ))
  }
}
