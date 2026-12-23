{
  lib,
  nix,
  python3Packages,
  pythonRuffCheckHook,
}:
python3Packages.buildPythonApplication {
  pname = "prepare-source";
  version = "0.1.0";
  pyproject = true;
  src = ./.;

  build-system = [ python3Packages.setuptools ];
  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [ nix ])
  ];
  nativeCheckInputs = with python3Packages; [
    mypy
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
  ];
  preCheck = ''
    mypy src/prepare_source
  '';
  pythonImportsCheck = [ "prepare_source" ];

  meta = {
    description = "Prepare a checkout or a pinned flake source for evaluation";
    mainProgram = "prepare-source";
    platforms = lib.platforms.linux ++ lib.platforms.darwin;
  };
}
