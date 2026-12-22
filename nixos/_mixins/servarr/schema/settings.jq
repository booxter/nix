include "openapi";

# TODO: Declare task times for upgrade planning when Servarr supports writing
# schedules. All four apps expose only GET on system/task and system/task/{id}.
# Sonarr and Radarr declined configurable run times:
# https://github.com/Sonarr/Sonarr/issues/2916
# https://github.com/Radarr/Radarr/issues/7429
# Lidarr discussed custom refresh intervals in https://github.com/Lidarr/Lidarr/issues/532
# Prowlarr API: https://github.com/Prowlarr/Prowlarr/blob/v3.1.0.5799/src/Prowlarr.Api.V1/openapi.json#L3838-L3881

# Scope management to policy and integrations. Host settings belong to
# NixOS and the three library managers receive indexers from Prowlarr.
def managed:
  test("^config/(mediamanagement|naming|downloadclient|indexer|importlist|metadata|metadataprovider|ui)$")
  or test("^(downloadclient|notification|applications|importlist|qualityprofile|qualitydefinition|metadataprofile|customformat|appprofile|indexerproxy|rootfolder|tag)$")
  or (. == "indexer" and $app == "prowlarr");

def resources:
  .paths as $paths |
  [ $paths | to_entries[] |
    select(.value.get and (.key | startswith($prefix))) |
    (.key | ltrimstr($prefix)) as $route |
    select($route | managed) |
    ($paths[.key + "/{id}"].put // .value.post) as $write |
    ($write.requestBody.content["application/json"].schema["$ref"] | split("/")[-1]) as $model |
    {key: $route, value: $model}
  ] | from_entries;

# IDs, server-generated status and discovery metadata are never declarations.
def writable:
  del(.id, .presets, .message, .implementationName, .infoLink, .configContract,
      .testCommand, .status, .capabilities, .added, .legacyUrls, .indexerUrls,
      .description, .definitionName, .sortName, .freeSpace, .totalSpace,
      .unmappedFolders, .accessible) |
  with_entries(select(.key | startswith("supports") | not)) |
  if has("implementation") then
    .fields = {type: "object"}
  else . end;

resources as $resources |
.components.schemas |
reduce ($resources | to_entries[]) as $entry (.;
  .[$entry.value].properties |= (
    writable |
    if $entry.key == "rootfolder" then del(.path)
    elif $entry.key == "tag" then del(.label)
    elif $entry.key == "qualitydefinition" then del(.title, .quality)
    else del(.name) end
  )
) |
# Use stable names for scores and preserve all undeclared format entries.
if has("QualityProfileResource") then
  .QualityProfileResource.properties |= (del(.formatItems) | .scores = {type: "object"}) |
  .CustomFormatSpecificationSchema.properties |= writable
else . end |
{version: $version, prefix: $prefix, resources: $resources,
 definitions: definitions(.; [$resources[]])}
