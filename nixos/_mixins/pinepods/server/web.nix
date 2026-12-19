{
  src,
  version,
  rustPlatform,
  rustc,
  trunk,
  wasm-bindgen-cli_0_2_130,
  binaryen,
  tailwindcss_3,
  openssl,
}:
rustPlatform.buildRustPackage {
  pname = "pinepods-web";
  inherit src version;
  sourceRoot = "source/web";
  cargoHash = "sha256-/q7n2GH/+KJ4ci30drLV6UVAM6I2PBKWKQvm6sOwQGs=";
  nativeBuildInputs = [
    trunk
    rustc.llvmPackages.lld
    wasm-bindgen-cli_0_2_130
    binaryen
    tailwindcss_3
    openssl
  ];

  env.RUSTFLAGS = ''--cfg=web_sys_unstable_apis --cfg getrandom_backend="wasm_js"'';
  postPatch = ''
    # Upstream pins Tailwind to prevent Trunk from selecting v4.
    substituteInPlace Trunk.toml \
      --replace-fail 'tailwindcss = "3.3.5"' 'tailwindcss = "${tailwindcss_3.version}"'
  '';

  buildPhase = ''
    runHook preBuild
    trunk build --offline --frozen --features server_build --release
    runHook postBuild
  '';
  doCheck = false;
  installPhase = ''
    runHook preInstall
    mkdir -p "$out"
    mv dist "$out/html"
    sh ../startup/csp-header.sh "$out/html/index.html" > "$out/csp.conf"
    find "$out/html" -type f \( -name '*.wasm' -o -name '*.js' -o -name '*.css' \) \
      -size +1k -exec gzip -9 -k {} +
    runHook postInstall
  '';
}
