{
  lib,
  fetchFromGitHub,
  php,
  frankenphp,
  jellyfin-ffmpeg,
  makeWrapper,
  bun,
  nodejs,
  stdenvNoCC,
}:
let
  withRedis = runtime: runtime.withExtensions ({ enabled, all }: enabled ++ [ all.redis ]);
  cli = withRedis php;
  runtimePath = lib.makeBinPath [
    cli
    jellyfin-ffmpeg
  ];
  # FrankenPHP embeds a thread-safe PHP and needs matching extensions.
  embedded = withRedis frankenphp.php;
in
cli.buildComposerProject2 (finalAttrs: {
  pname = "watchstate";
  version = "1.11.3";
  src = fetchFromGitHub {
    owner = "arabcoders";
    repo = "watchstate";
    tag = "v${finalAttrs.version}";
    hash = "sha256-dd04Ykjq6LmGdGZ4wfiNSgw1eFk3Sbw/rOxAKIpQ1NQ=";
  };
  vendorHash = "sha256-sOgN6/Cn5d/UTVnRqEn/pYL3imBKjrc4JEiK7e5jrpA=";
  nativeBuildInputs = [ makeWrapper ];

  # The repository updater refreshes both Composer and Bun hashes.
  passthru.updateScript = null;
  passthru.webDeps = stdenvNoCC.mkDerivation {
    pname = "watchstate-web-deps";
    inherit (finalAttrs) version src;
    nativeBuildInputs = [ bun ];
    buildPhase = ''
      export HOME="$TMPDIR"
      cd frontend
      bun install --frozen-lockfile --ignore-scripts --no-progress
    '';
    installPhase = ''
      mv node_modules "$out"
    '';
    dontFixup = true;
    outputHashMode = "recursive";
    outputHash = "sha256-etkwWtTBGD/NqLTSmpkIXZYI8qH/+E7dzCZfYlBlwVU=";
  };

  passthru.web = stdenvNoCC.mkDerivation {
    pname = "watchstate-web";
    inherit (finalAttrs) version src;
    nativeBuildInputs = [
      nodejs
      bun
    ];
    # Use the browser's system fonts instead of querying font providers during generation.
    postPatch = ''
      substituteInPlace frontend/nuxt.config.ts \
        --replace-fail 'ssr: false,' 'ssr: false, ui: { fonts: false },'
    '';
    buildPhase = ''
      export HOME="$TMPDIR" NODE_ENV=production NUXT_TELEMETRY_DISABLED=1
      cd frontend
      cp -r ${finalAttrs.passthru.webDeps} node_modules
      chmod -R u+w node_modules
      patchShebangs node_modules
      bun run generate
    '';
    installPhase = ''
      test -s exported/index.html
      mv exported "$out"
    '';
  };

  postPatch = ''
    substituteInPlace config/config.php --replace-fail "'dev-master'" "'v$version'"
  '';

  preInstall = ''
    rm -r frontend container tests .github .githooks
    cp -r ${finalAttrs.passthru.web} public/exported
  '';

  postInstall = ''
    app="$out/share/php/watchstate"
    mkdir -p "$out/bin" "$out/etc" "$TMPDIR/state"
    # Generate upstream's stderr logging and exception redaction policy at build time.
    IN_CONTAINER=1 WS_DATA_PATH="$TMPDIR/state" WS_CACHE_NULL=1 \
      ${lib.getExe cli} "$app/bin/console" system:php > "$out/etc/watchstate.ini"
    grep -q '^memory_limit=' "$out/etc/watchstate.ini"

    makeWrapper ${lib.getExe frankenphp} "$out/bin/watchstate" \
      --set PHP_INI_SCAN_DIR "${embedded}/lib:$out/etc" \
      --prefix PATH : ${runtimePath} \
      --add-flags "php-server --root $app/public"
    makeWrapper ${lib.getExe cli} "$out/bin/watchstate-console" \
      --set PHP_INI_SCAN_DIR "${cli}/lib:$out/etc" \
      --prefix PATH : ${runtimePath} \
      --add-flags "$app/bin/console"
  '';

  meta = {
    description = "Synchronize playback state between media servers";
    homepage = "https://github.com/arabcoders/watchstate";
    changelog = "https://github.com/arabcoders/watchstate/releases/tag/v${finalAttrs.version}";
    license = lib.licenses.mit;
    mainProgram = "watchstate";
    platforms = [ "x86_64-linux" ];
  };
})
