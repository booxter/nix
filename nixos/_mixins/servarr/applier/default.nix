{
  lib,
  callPackage,
  python3,
  pythonRuffCheckHook,
}:
python3.pkgs.buildPythonApplication {
  pname = "servarr-config";
  version = "0.1.0";
  pyproject = true;
  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.fileFilter (f: f.hasExt "py" || f.hasExt "toml") ./.;
  };
  build-system = [ python3.pkgs.setuptools ];
  dependencies = with python3.pkgs; [
    (callPackage ../../../../pkgs/config-reconcile { })
    httpx
    ijson
    jsonschema
    pydantic
  ];
  __darwinAllowLocalNetworking = true;
  nativeCheckInputs = with python3.pkgs; [
    mypy
    pytestCheckHook
    pytest-cov
    types-jsonschema
    pythonRuffCheckHook
  ];
  preCheck = "mypy src/servarr_config";
  pytestFlags = [
    "--cov=servarr_config"
    "--cov-report=term-missing"
    "--cov-fail-under=80"
  ];
  pythonImportsCheck = [ "servarr_config.cli" ];
  meta = {
    description = "Reconcile declarative Servarr settings";
    license = lib.licenses.mit;
    mainProgram = "servarr-config";
    platforms = lib.platforms.unix;
  };
}
