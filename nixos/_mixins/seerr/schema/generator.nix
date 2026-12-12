{
  lib,
  buildNpmPackage,
  fetchFromGitHub,
}:

buildNpmPackage rec {
  pname = "ts-json-schema-generator";
  version = "3.0.0-next.3";

  src = fetchFromGitHub {
    owner = "vega";
    repo = "ts-json-schema-generator";
    tag = "v${version}";
    hash = "sha256-o7/Vm6uGczx+cL1rZvCLYC60AJaASbPj72Q7buUhThQ=";
  };

  npmDepsFetcherVersion = 2;
  npmDepsHash = "sha256-bt29Xiow6ZXIbIAN2xxt3Rv/b9rGSuzeEugCdTgYw+A=";
  npmFlags = [ "--ignore-scripts" ];

  meta = {
    description = "Generate JSON Schema from TypeScript models";
    homepage = "https://github.com/vega/ts-json-schema-generator";
    license = lib.licenses.mit;
    mainProgram = "ts-json-schema-generator";
    platforms = lib.platforms.unix;
  };
}
