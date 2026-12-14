{ python3, pythonRuffCheckHook }:
python3.pkgs.buildPythonPackage {
  pname = "config-reconcile";
  version = "0.1.0";
  pyproject = true;
  src = ./.;
  build-system = [ python3.pkgs.setuptools ];
  __darwinAllowLocalNetworking = true;
  dependencies = with python3.pkgs; [
    httpx
    pydantic
  ];
  nativeCheckInputs = with python3.pkgs; [
    mypy
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
  ];
  preCheck = "mypy src";
  pytestFlags = [
    "--cov=config_reconcile"
    "--cov-fail-under=90"
  ];
}
