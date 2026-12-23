{
  atomic-file-writes,
  cpulimit,
  lib,
  python3,
  pythonRuffCheckHook,
}:
python3.pkgs.buildPythonApplication {
  pname = "audiomxd-limit";
  version = "0.1.0";
  pyproject = true;
  src = ./.;

  build-system = [ python3.pkgs.setuptools ];
  dependencies = [
    atomic-file-writes
    python3.pkgs.psutil
  ];
  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [ cpulimit ])
  ];

  nativeCheckInputs = with python3.pkgs; [
    mypy
    types-psutil
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
  ];
  preCheck = ''
    mypy src tests
  '';
  pythonImportsCheck = [ "audiomxd_limit" ];

  meta = {
    description = "Limit runaway audio routing at the macOS login window";
    mainProgram = "audiomxd-limit";
    platforms = lib.platforms.darwin;
  };
}
