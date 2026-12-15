{
  fetchurl,
  jq,
  runCommand,
}:
let
  inherit (import ./image-pin.nix) tag openapi;
  spec = fetchurl {
    url = builtins.replaceStrings [ "{tag}" ] [ tag ] openapi.url;
    inherit (openapi) hash;
  };
in
runCommand "pinepods-schema.json" { } ''
  ${jq}/bin/jq -eS --arg tag ${tag} -f ${./schema.jq} ${spec} > "$out"
''
