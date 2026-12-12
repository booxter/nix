{
  lib,
  callPackage,
  python3,
  pythonRuffCheckHook,
}:
python3.pkgs.buildPythonApplication {
  pname = "jellyfin-config";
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
    pydantic
  ];
  __darwinAllowLocalNetworking = true;
  nativeCheckInputs = with python3.pkgs; [
    mypy
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
  ];
  preCheck = "mypy src/jellyfin_config";
  pytestFlags = [
    "--cov=jellyfin_config"
    "--cov-report=term-missing"
    "--cov-fail-under=80"
  ];
  pythonImportsCheck = [ "jellyfin_config.cli" ];
  meta = {
    description = "Reconcile declarative Jellyfin settings";
    license = lib.licenses.mit;
    mainProgram = "jellyfin-config";
    platforms = lib.platforms.unix;
  };
}
