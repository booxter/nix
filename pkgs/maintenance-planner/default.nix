{
  atomicFileWrites,
  python3Packages,
  pythonRuffCheckHook,
  maintenanceInput,
}:
python3Packages.buildPythonApplication {
  pname = "maintenance-planner";
  version = "0.1.0";
  pyproject = true;
  src = ./.;
  build-system = [ python3Packages.setuptools ];
  dependencies = with python3Packages; [
    atomicFileWrites
    ortools
    pydantic
    tabulate
  ];

  nativeCheckInputs = with python3Packages; [
    mypy
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
    types-tabulate
  ];
  env.MAINTENANCE_INPUT = maintenanceInput;
  preCheck = ''
    mypy src tests
  '';
  pythonImportsCheck = [ "maintenance_planner" ];
}
