{
  lib,
  python3,
  pythonRuffCheckHook,
}:
python3.pkgs.buildPythonApplication {
  pname = "radarr-movie-profiles";
  version = "0.1.0";
  pyproject = true;
  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.fileFilter (f: f.hasExt "py" || f.hasExt "toml") ./.;
  };
  build-system = [ python3.pkgs.setuptools ];
  dependencies = with python3.pkgs; [
    httpx
    ijson
    pydantic
  ];
  __darwinAllowLocalNetworking = true;
  nativeCheckInputs = with python3.pkgs; [
    mypy
    pytestCheckHook
    pytest-cov
    pythonRuffCheckHook
  ];
  preCheck = "mypy src/radarr_movie_profiles";
  pytestFlags = [
    "--cov=radarr_movie_profiles"
    "--cov-report=term-missing"
    "--cov-fail-under=80"
  ];
  pythonImportsCheck = [ "radarr_movie_profiles.cli" ];
  meta = {
    description = "Assign Radarr quality profiles by library";
    license = lib.licenses.mit;
    mainProgram = "radarr-movie-profiles";
    platforms = lib.platforms.unix;
  };
}
