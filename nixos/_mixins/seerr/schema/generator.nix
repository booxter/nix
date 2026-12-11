{
  lib,
  buildNpmPackage,
  fetchFromGitHub,
}:

buildNpmPackage rec {
  pname = "ts-json-schema-generator";
  version = "2.10.0";

  src = fetchFromGitHub {
    owner = "vega";
    repo = "ts-json-schema-generator";
    tag = "v${version}";
    hash = "sha256-AQs9J9V7my49RMpnuwdTvCX9GWs9+MCRrs9yKMdMMRM=";
  };

  npmDepsFetcherVersion = 2;
  npmDepsHash = "sha256-+4w+QfnhAu4065ddcRfW7kJL10EAVYXjyWg18+GFqxg=";
  npmFlags = [ "--ignore-scripts" ];

  meta = {
    description = "Generate JSON Schema from TypeScript models";
    homepage = "https://github.com/vega/ts-json-schema-generator";
    license = lib.licenses.mit;
    mainProgram = "ts-json-schema-generator";
    platforms = lib.platforms.unix;
  };
}
