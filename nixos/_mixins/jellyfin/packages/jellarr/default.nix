{
  lib,
  pkgs,
  src,
  ...
}:
let
  nodejs = pkgs.nodejs_26;
  pnpm = pkgs.pnpm_12.override { nodejs-slim = nodejs; };
in
pkgs.stdenvNoCC.mkDerivation (finalAttrs: {
  buildPhase = ''
    runHook preBuild
    pnpm build
    runHook postBuild
  '';

  doCheck = true;
  checkPhase = ''
    runHook preCheck
    pnpm test
    runHook postCheck
  '';

  CI = "true";
  __darwinAllowLocalNetworking = true;

  installPhase = ''
    runHook preInstall
    install -Dm644 -t $out/share bundle.cjs
    makeWrapper ${lib.getExe nodejs} $out/bin/jellarr \
      --add-flags "$out/share/bundle.cjs"
    runHook postInstall
  '';

  meta = {
    description = "Declarative Jellyfin configuration engine (TypeScript, bundled)";
    homepage = "https://github.com/venkyr77/jellarr";
    license = lib.licenses.agpl3Only;
    mainProgram = "jellarr";
    platforms = lib.platforms.all;
  };

  nativeBuildInputs = [
    pkgs.makeBinaryWrapper
    nodejs
    pnpm
    pkgs.pnpmConfigHook
  ];

  pname = "jellarr";

  pnpmDeps = pkgs.fetchPnpmDeps {
    inherit pnpm;
    fetcherVersion = 5;
    hash = "sha256-J9eUPNYt40XQUlsEjtMWmWYN2jO8g7IEsHc9k9ntSbY=";
    inherit (finalAttrs) pname src version;
  };

  inherit src;

  version = "0.1.0";
})
