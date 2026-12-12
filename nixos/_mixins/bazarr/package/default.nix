{
  atomic-file-writes,
  callPackage,
  lib,
  python3,
  pythonRuffCheckHook,
}:
let
  pythonPackages = python3.pkgs;
in
pythonPackages.buildPythonApplication {
  pname = "bazarr-config";
  version = "0.1.0";
  pyproject = true;

  src = ./.;

  build-system = [ pythonPackages.setuptools ];
  dependencies = [
    atomic-file-writes
    (callPackage ../../../../pkgs/config-reconcile { })
    pythonPackages.httpx
    pythonPackages.pydantic
    pythonPackages.ruamel-yaml
  ];

  nativeCheckInputs = [
    pythonPackages.mypy
    pythonPackages.pytestCheckHook
    pythonPackages.pytest-cov
    pythonRuffCheckHook
  ];
  __darwinAllowLocalNetworking = true;

  preCheck = ''
    mypy src/bazarr_config
  '';

  pythonImportsCheck = [ "bazarr_config" ];

  meta = {
    description = "Reconcile Bazarr configuration";
    license = lib.licenses.mit;
    mainProgram = "enforce-bazarr-auth-config";
    platforms = lib.platforms.unix;
  };
}
