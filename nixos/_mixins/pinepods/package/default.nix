{
  callPackage,
  lib,
  python3,
  pythonRuffCheckHook,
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
