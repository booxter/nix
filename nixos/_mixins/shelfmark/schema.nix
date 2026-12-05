{
  python314,
  shelfmark,
  stdenvNoCC,
}:
let
  python = python314.withPackages (
    ps:
    shelfmark.pythonPath
    ++ [
      ps.pydantic
      ps.pytest
    ]
  );
in
stdenvNoCC.mkDerivation {
  pname = "shelfmark-settings-schema";
  inherit (shelfmark)
    version
    src
    patches
    patchFlags
    ;

  nativeBuildInputs = [ python ];
  doCheck = true;

  buildPhase = ''
    runHook preBuild
    PYTHONPATH=${./applier/src} python -m shelfmark_config.schema \
      --source "$PWD" --version ${shelfmark.version} --output schema.json
    runHook postBuild
  '';

  installPhase = ''
    mkdir "$out"
    cp schema.json "$out/schema.json"
  '';

  checkPhase = ''
    PYTHONPATH="$PWD" python -m pytest -o addopts= \
      tests/core/test_password_field_values.py tests/core/test_action_secrets.py
  '';
}
