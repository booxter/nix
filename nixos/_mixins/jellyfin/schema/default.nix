{
  fetchurl,
  jellyfin,
  jq,
  runCommand,
}:
let
  spec = fetchurl {
    url = "https://api.jellyfin.org/openapi/stable/jellyfin-openapi-${jellyfin.version}.json";
    hash = "sha256-AqYGSRa34I8fHY1//B+xx2I98ON4cp/Nf9NTdmhoA24=";
  };
in
runCommand "jellyfin-settings-${jellyfin.version}.json" { nativeBuildInputs = [ jq ]; } ''
  jq -e --arg version "${jellyfin.version}" '.info.version == ($version + ".0")' ${spec}
  jq -L ${../../../../lib} -S --slurpfile resources ${../resources.json} -f ${./settings.jq} ${spec} > "$out"
''
