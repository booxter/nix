{
  lib,
  buildNpmPackage,
  fetchFromGitHub,
}:

buildNpmPackage rec {
  pname = "ts-json-schema-generator";
  version = "3.0.0";

  src = fetchFromGitHub {
    owner = "vega";
    repo = "ts-json-schema-generator";
    tag = "v${version}";
    hash = "sha256-PL959Pb7gEh2rVzjP222raptPKA/fjGyf2b33N2aT9Q=";
  };

  npmDepsFetcherVersion = 2;
  npmDepsHash = "sha256-HbVFJzO+77PUGSX3LhMqe/jCHiXO6rvJz0XSlGS5Zs4=";
  npmFlags = [ "--ignore-scripts" ];

  meta = {
    description = "Generate JSON Schema from TypeScript models";
    homepage = "https://github.com/vega/ts-json-schema-generator";
    license = lib.licenses.mit;
    mainProgram = "ts-json-schema-generator";
    platforms = lib.platforms.unix;
  };
}
