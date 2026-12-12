{
  lib,
  pkgs,
  runCommand,
  jq,
}:
let
  generate =
    name: version:
    let
      package = pkgs.${name};
      api = "${lib.strings.toSentenceCase name}.Api.V${version}";
    in
    ''
      jq -L ${../../../../lib} -S --arg app ${name} --arg version ${package.version} \
        --arg prefix /api/v${version}/ -f ${./settings.jq} \
        ${package.src}/src/${api}/openapi.json > "$out/${name}.json"
    '';
in
runCommand "servarr-schemas" { nativeBuildInputs = [ jq ]; } ''
  mkdir "$out"
  ${generate "radarr" "3"}
  ${generate "sonarr" "3"}
  ${generate "lidarr" "1"}
  ${generate "prowlarr" "1"}
''
