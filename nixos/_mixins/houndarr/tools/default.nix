{
  callPackage,
  houndarr,
  lib,
  python3Packages,
  pythonRuffCheckHook,
}:
python3Packages.buildPythonApplication {
  pname = "houndarr-tools";
  version = "0.1.0";
  pyproject = true;

  src = ./.;

  build-system = [ python3Packages.setuptools ];
  dependencies = [
    (callPackage ../../../../pkgs/config-reconcile { })
    houndarr
  ]
  ++ (with python3Packages; [
    httpx
    jsonschema
    prometheus-client
    pydantic
  ]);

  nativeCheckInputs = with python3Packages; [
    mypy
    pytestCheckHook
    pytest-cov
    types-jsonschema
    pythonRuffCheckHook
  ];

  preCheck = ''
    mypy src/houndarr_tools
  '';

  pythonImportsCheck = [ "houndarr_tools" ];

  meta = {
    description = "Reconciliation and status helpers for Houndarr";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
  };
}
