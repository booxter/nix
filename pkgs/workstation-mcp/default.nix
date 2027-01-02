{
  lib,
  python3,
  pythonRuffCheckHook,
}:
let
  inherit (python3) pkgs;
in
pkgs.buildPythonApplication {
  pname = "workstation-mcp";
  version = "0.1.0";
  pyproject = true;
  src = ./.;
  build-system = [ pkgs.setuptools ];
  dependencies = [
    pkgs.mcp
    pkgs.pydantic
  ];
  nativeCheckInputs = [
    pkgs.mypy
    pkgs.pytestCheckHook
    pkgs.pytest-cov
    pythonRuffCheckHook
  ];
  preCheck = ''
    mypy src tests
  '';

  meta = {
    description = "MCP tools for a development workstation";
    mainProgram = "workstation-mcp";
    platforms = lib.platforms.linux ++ lib.platforms.darwin;
  };
}
