{
  audiobookshelf,
  jq,
  python3,
  pythonRuffCheckHook,
  runCommand,
}:
let
  extractor = python3.pkgs.buildPythonApplication {
    pname = "audiobookshelf-defaults";
    version = "0.1.0";
    pyproject = true;
    src = ./.;
    build-system = [ python3.pkgs.setuptools ];
    dependencies = with python3.pkgs; [
      tree-sitter
      tree-sitter-javascript
    ];
    nativeCheckInputs = with python3.pkgs; [
      mypy
      pytestCheckHook
      pytest-cov
      pythonRuffCheckHook
    ];
    preCheck = "mypy src";
    env.SERVER = "${audiobookshelf.src}/server";
    pytestFlags = [
      "--cov=audiobookshelf_defaults"
      "--cov-fail-under=90"
    ];
  };
in
runCommand "audiobookshelf-schema.json" { } ''
  set -o pipefail
  ${extractor}/bin/audiobookshelf-defaults ${audiobookshelf.src}/server |
    ${jq}/bin/jq -S --arg version ${audiobookshelf.version} \
      --slurpfile api ${audiobookshelf.src}/docs/openapi.json -f ${./settings.jq} > "$out"
''
