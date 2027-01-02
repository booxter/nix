{
  lib,
  buildGoModule,
  fetchFromGitHub,
  python3,
  curl,
}:
buildGoModule (finalAttrs: {
  pname = "tunnel-client";
  version = "0.0.23";
  src = fetchFromGitHub {
    owner = "openai";
    repo = "tunnel-client";
    tag = "v${finalAttrs.version}";
    hash = "sha256-TApZt1K3jn0NGGT/bgE3WkNtJZUxBvfj6V4jncyVj+c=";
  };

  vendorHash = "sha256-XhGvIzFIJY9RLnUcK52IETfSfr9N4nFZ31G7NGGyGwk=";
  subPackages = [ "cmd/client" ];
  env.CGO_ENABLED = 0;
  postInstall = ''
    mv "$out/bin/client" "$out/bin/tunnel-client"
    install -Dm644 -t "$out/share/doc/tunnel-client" LICENSE NOTICE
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
  };
})
