{
  lib,
  coreutils,
  atomicFileWrites,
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
    atomicFileWrites
    pkgs.anyio
    pkgs.mcp
    pkgs.pydantic
    pkgs.pygit2
  ];
  nativeCheckInputs = [
    coreutils
    pkgs.mypy
    pkgs.pytestCheckHook
    pkgs.pytest-cov
    pythonRuffCheckHook
  ];
  preCheck = ''
    mypy src tests
    export SSH_AUTH_SOCK=/unavailable
    export CONTROL_PLANE_API_KEY=test-only
  '';

  meta = {
    description = "MCP tools for a development workstation";
    mainProgram = "workstation-mcp";
    platforms = lib.platforms.linux ++ lib.platforms.darwin;
  };
}
