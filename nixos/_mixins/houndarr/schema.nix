{
  houndarr,
  python3,
  runCommand,
}:
let
  # The server package is Linux-only. Its Python models are portable.
  python = python3.withPackages (_: houndarr.dependencies);
in
runCommand "houndarr-schema.json" { } ''
  export PYTHONPATH=${houndarr.src}/src:${./tools/src}
  ${python}/bin/python -m houndarr_tools.schema > "$out"
''
