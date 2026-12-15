{
  callPackage,
  lib,
  python3,
  pythonRuffCheckHook,
  ruff,
}:
let
  pythonPackages = python3.pkgs;
in
pythonPackages.buildPythonApplication {
  pname = "pinepods-tools";
  version = "0.1.0";
  pyproject = true;

  src = ./.;

  build-system = [ pythonPackages.setuptools ];
  nativeBuildInputs = [
    pythonPackages.datamodel-code-generator
    ruff
  ];
  preBuild = ''
    datamodel-codegen \
      --input ${../schema.json} --input-file-type openapi \
      --output src/pinepods_tools/generated.py \
      --output-model-type pydantic_v2.BaseModel \
      --target-python-version 3.13 --disable-timestamp \
      --formatters builtin --strict-types str bytes int float bool \
      --custom-file-header '# ruff: noqa: E501'
    ruff format --config ${../../../../ruff.toml} src/pinepods_tools/generated.py
  '';
  dependencies = with pythonPackages; [
    (callPackage ../../../../pkgs/config-reconcile { })
    argon2-cffi
    httpx
    pydantic
  ];

  nativeCheckInputs = with pythonPackages; [
    mypy
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
  ];

  preCheck = ''
    mypy src/pinepods_tools
  '';

  pythonImportsCheck = [ "pinepods_tools" ];

  meta = {
    description = "Bootstrap PinePods and manage subscription settings";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
  };
}
