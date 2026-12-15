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
  pname = "audiobookshelf-tools";
  version = "0.1.0";
  pyproject = true;

  src = ./.;

  build-system = [ pythonPackages.setuptools ];
  preBuild = ''
    cp ${../schema.json} src/audiobookshelf_tools/schema.json
  '';
  dependencies = with pythonPackages; [
    (callPackage ../../../../pkgs/config-reconcile { })
    httpx
    jsonschema
    pydantic
    pystemd
  ];

  nativeCheckInputs = with pythonPackages; [
    mypy
    pytestCheckHook
    pytest-cov
    types-jsonschema
    pythonRuffCheckHook
  ];

  preCheck = ''
    mypy src/audiobookshelf_tools
  '';

  pythonImportsCheck = [ "audiobookshelf_tools" ];

  meta = {
    description = "Reconcile Audiobookshelf settings and libraries";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
  };
}
