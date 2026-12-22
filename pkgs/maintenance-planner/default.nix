{
  python3Packages,
  pythonRuffCheckHook,
  maintenanceInput,
}:
python3Packages.buildPythonPackage {
  pname = "maintenance-planner";
  version = "0.1.0";
  pyproject = true;
  src = ./.;
  build-system = [ python3Packages.setuptools ];
  dependencies = with python3Packages; [
    ortools
    pydantic
  ];

  nativeCheckInputs = with python3Packages; [
    mypy
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
  ];
  env.MAINTENANCE_INPUT = maintenanceInput;
  preCheck = ''
    mypy src tests
  '';
  pythonImportsCheck = [ "maintenance_planner" ];
}
