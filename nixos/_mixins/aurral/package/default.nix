{
  callPackage,
  lib,
  python3,
  pythonRuffCheckHook,
}:
python3.pkgs.buildPythonApplication {
  pname = "aurral-config";
  version = "0.1.0";
  pyproject = true;
  src = ./.;
  build-system = [ python3.pkgs.setuptools ];
  preBuild = ''
    cp ${../schema.json} src/aurral_config/schema.json
  '';
  dependencies = with python3.pkgs; [
    (callPackage ../../../../pkgs/config-reconcile { })
    httpx
    jsonschema
    pydantic
  ];
  nativeCheckInputs = with python3.pkgs; [
    mypy
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
    types-jsonschema
  ];
  preCheck = "mypy src";
  meta = {
    description = "Reconcile Aurral settings, music folders and Lidarr";
    mainProgram = "aurral-config";
    platforms = lib.platforms.linux;
  };
}
