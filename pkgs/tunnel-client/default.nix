{
  lib,
  stdenvNoCC,
  fetchurl,
  unzip,
  python3,
  curl,
}:
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "tunnel-client";
  version = "0.0.23";
  src = fetchurl {
    url = "https://github.com/openai/tunnel-client/releases/download/v${finalAttrs.version}/tunnel-client-v${finalAttrs.version}-linux-amd64.zip";
    hash = "sha256-7+yUFcSlZfVp2Ty1NXgkKL9T0OyVZq+7gKNS6FJcGS8=";
  };

  nativeBuildInputs = [ unzip ];
  sourceRoot = ".";
  dontStrip = true;
  installPhase = ''
    runHook preInstall
    install -Dm755 tunnel-client "$out/bin/tunnel-client"
    install -Dm644 -t "$out/share/doc/tunnel-client" LICENSE NOTICE *-licenses.txt
    runHook postInstall
  '';

  doInstallCheck = true;
  nativeInstallCheckInputs = [
    python3
    curl
  ];
  installCheckPhase = ''
    runHook preInstallCheck
    export HOME="$TMPDIR"
    client="$out/bin/tunnel-client"
    "$client" --version | grep -F "${finalAttrs.version}"
    "$client" run --help >/dev/null

    mkdir health
    touch health/healthz health/readyz
    echo 'commands_poll_last_successful_timestamp_seconds 1' > health/metrics
    python -m http.server 8080 --bind 127.0.0.1 --directory health &
    fixture=$!
    trap 'kill "$fixture"' EXIT
    curl -fsS --retry-connrefused --retry 3 http://127.0.0.1:8080/healthz
    "$client" health --url http://127.0.0.1:8080 --require-control-plane-poll
    kill "$fixture"
    trap - EXIT
    runHook postInstallCheck
  '';

  meta = {
    description = "OpenAI Secure MCP Tunnel client without the optional Cloudflare companion";
    homepage = "https://github.com/openai/tunnel-client";
    license = lib.licenses.asl20;
    mainProgram = "tunnel-client";
    platforms = [ "x86_64-linux" ];
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
})
