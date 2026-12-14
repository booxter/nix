{
  callPackage,
  lib,
  python3,
  pythonRuffCheckHook,
  ruff,
}:
python3.pkgs.buildPythonApplication {
  pname = "shelfmark-config";
  version = "0.1.0";
  pyproject = true;

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.fileFilter (
      file: file.hasExt "py" || file.hasExt "toml" || file.name == "py.typed"
    ) ./.;
  };

  build-system = [ python3.pkgs.setuptools ];
  dependencies = with python3.pkgs; [
    (callPackage ../../../../pkgs/config-reconcile { })
    httpx
    jsonschema
    pydantic
  ];

  nativeBuildInputs = [
    python3.pkgs.datamodel-code-generator
    ruff
  ];
  __darwinAllowLocalNetworking = true;
  nativeCheckInputs = with python3.pkgs; [
    mypy
    pytestCheckHook
    pytest-cov
    types-jsonschema
    pythonRuffCheckHook
  ];

  preBuild = ''
    cp ${../schema.json} src/shelfmark_config/schema.json
    datamodel-codegen \
      --input src/shelfmark_config/schema.json \
      --input-file-type jsonschema \
      --output src/shelfmark_config/generated.py \
      --output-model-type pydantic_v2.BaseModel \
      --class-name Settings \
      --target-python-version 3.13 \
      --field-constraints --use-annotated --use-union-operator \
      --strict-types str bytes int float bool \
      --extra-fields forbid --disable-timestamp \
      --custom-file-header '# ruff: noqa: E501'
    ruff format --config ${../../../../ruff.toml} src/shelfmark_config/generated.py
  '';

  preCheck = ''
    mypy src/shelfmark_config
  '';
  pytestFlags = [
    "--cov=shelfmark_config"
    "--cov-report=term-missing"
    "--cov-fail-under=80"
  ];
  pythonImportsCheck = [ "shelfmark_config.generated" ];

  meta = {
    description = "Apply declarative Shelfmark settings";
    license = lib.licenses.mit;
    mainProgram = "shelfmark-config";
    platforms = lib.platforms.unix;
  };
}
