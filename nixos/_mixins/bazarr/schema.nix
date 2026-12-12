{
  bazarr,
  callPackage,
  runCommand,
}:
let
  package = callPackage ./package { };
in
runCommand "bazarr-schema.json" { } ''
  ${package}/bin/bazarr-schema ${bazarr.src}/bazarr/app/config.py ${bazarr.version} > "$out"
''
