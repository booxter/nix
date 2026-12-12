{
  lib,
  callPackage,
  python3,
  pythonRuffCheckHook,
}:
python3.pkgs.buildPythonApplication {
  pname = "seerr-config";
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
  postPatch = ''
    cp ${../resources.json} src/seerr_config/resources.json
  '';
  nativeCheckInputs = with python3.pkgs; [
    mypy
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
  ];
  preCheck = "mypy src/seerr_config";
  pytestFlags = [
    "--cov=seerr_config"
    "--cov-report=term-missing"
    "--cov-fail-under=80"
  ];
  pythonImportsCheck = [ "seerr_config.cli" ];
  meta = {
    description = "Reconcile declarative Seerr settings";
    license = lib.licenses.mit;
    mainProgram = "seerr-config";
    platforms = lib.platforms.unix;
  };
}
