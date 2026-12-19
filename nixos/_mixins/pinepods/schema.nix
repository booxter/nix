{
  callPackage,
  jq,
  runCommand,
}:
let
  server = callPackage ./server { };
in
runCommand "pinepods-schema.json" { } ''
  ${jq}/bin/jq -eS --arg tag ${server.version} -f ${./schema.jq} ${server.src}/rust-api/openapi.json > "$out"
''
