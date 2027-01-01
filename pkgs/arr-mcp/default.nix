{
  autoPatchelfHook,
  buildNpmPackage,
  fetchFromGitHub,
  lib,
  makeWrapper,
  nodejs_24,
  stdenv,
}:

buildNpmPackage rec {
  pname = "arr-mcp";
  version = "2.14.1";

  src = fetchFromGitHub {
    owner = "bardesss";
    repo = "arr-mcp";
    tag = "v${version}";
    hash = "sha256-uemjPPDE2CoqJadNr65W9rCg4GZ8/x2OGw6Tezscss4=";
  };

  patches = [ ../../patches/arr-mcp-loopback.patch ];

  nodejs = nodejs_24;
  npmDepsHash = "sha256-bzjJYvQ02eRuxbRl0IDEsa2LxIywMhzUPfd6cs+SxTw=";
  npmFlags = [ "--ignore-scripts" ];

  nativeBuildInputs = [
    autoPatchelfHook
    makeWrapper
  ];
  buildInputs = [ stdenv.cc.cc.lib ];

  installPhase = ''
    runHook preInstall

    npm prune --omit=dev --ignore-scripts --offline --no-audit
    # Use the same Node-API prebuilt addon as upstream's container, but retain
    # only the binary for this platform so autoPatchelf can fix its libraries.
    find node_modules/better-sqlite3/prebuilds -name '*.node' \
      ! -name 'linux-${if stdenv.hostPlatform.isAarch64 then "arm64" else "x64"}.node' -delete

    mkdir -p "$out/lib/arr-mcp" "$out/bin"
    cp -r dist node_modules package.json "$out/lib/arr-mcp/"
    makeWrapper ${lib.getExe nodejs} "$out/bin/arr-mcp" \
      --add-flags "$out/lib/arr-mcp/dist/src/index.js" \
      --set ARR_MCP_VERSION "${version}" \
      --set NODE_ENV production

    runHook postInstall
  '';

  meta = {
    description = "Model Context Protocol server for the self-hosted media stack";
    homepage = "https://github.com/bardesss/arr-mcp";
    changelog = "https://github.com/bardesss/arr-mcp/releases/tag/v${version}";
    license = lib.licenses.mit;
    mainProgram = "arr-mcp";
    platforms = [
      "x86_64-linux"
      "aarch64-linux"
    ];
  };
}
