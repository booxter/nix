{
  fetchurl,
  jq,
  runCommand,
}:
let
  inherit (import ./image-pin.nix) tag;
  spec = fetchurl {
    url = "https://raw.githubusercontent.com/madeofpendletonwool/PinePods/${tag}/rust-api/openapi.json";
    hash = "sha256-TTDT82rC6yc4VTmeR7tuRtNLmaHkzzPJPjJVFoFwNrM=";
  };
in
runCommand "pinepods-schema.json" { } ''
  ${jq}/bin/jq -eS --arg tag ${tag} -f ${./schema.jq} ${spec} > "$out"
''
