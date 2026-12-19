{
  lib,
  callPackage,
  fetchFromGitHub,
  rustPlatform,
  pkg-config,
  aws-lc,
  openssl,
  sqlite,
  zstd,
  makeWrapper,
  cacert,
  ffmpeg-headless,
  yt-dlp,
}:
rustPlatform.buildRustPackage (finalAttrs: {
  pname = "pinepods";
  version = "0.9.3";
  src = fetchFromGitHub {
    owner = "madeofpendletonwool";
    repo = "PinePods";
    tag = finalAttrs.version;
    hash = "sha256-qQ/JSk4anTXh/tXZgIfwRPRvs7SyJQdVcWKYpKXI6c0=";
  };

  sourceRoot = "source/rust-api";
  cargoHash = "sha256-xcs6Us8rPfO7Zswdwnj0tttY+uNu/7dNMHeK354wNoA=";
  nativeBuildInputs = [
    pkg-config
    makeWrapper
  ];
  buildInputs = [
    aws-lc
    openssl
    sqlite
    zstd
  ];
  env.LIBSQLITE3_SYS_USE_PKG_CONFIG = "1";

  postPatch = ''
    substituteInPlace src/main.rs \
      --replace-fail '[0, 0, 0, 0], config.server.port' '[127, 0, 0, 1], config.server.port'
    substituteInPlace src/database/server_settings.rs \
      --replace-fail '/pinepods/current_version' "$out/share/pinepods/current_version"
  '';

  # The integration suite needs running database servers. Exercise SQLite in the VM.
  cargoTestFlags = [ "--lib" ];
  preCheck = ''
    export SSL_CERT_FILE=${cacert}/etc/ssl/certs/ca-bundle.crt
  '';
  postInstall = ''
    mkdir -p "$out/share/pinepods"
    echo "$version" > "$out/share/pinepods/current_version"
    wrapProgram "$out/bin/pinepods-api" \
      --prefix PATH : ${
        lib.makeBinPath [
          ffmpeg-headless
          yt-dlp
        ]
      }
  '';

  passthru =
    let
      release = { inherit (finalAttrs) src version; };
    in
    {
      updateScript = [
        "bash"
        "-euc"
        ''
          nix-update --flake --system "$UPDATE_NIX_SYSTEM" --use-github-releases --subpackage web "$UPDATE_NIX_ATTR_PATH"
          nix run .#update-pinepods-schema
        ''
      ];
      web = callPackage ./web.nix release;
      migrations = callPackage ./migrations.nix release;
      ai = callPackage ./ai.nix release;
    };

  meta = {
    description = "Self-hosted podcast server";
    homepage = "https://www.pinepods.online";
    changelog = "https://github.com/madeofpendletonwool/PinePods/releases/tag/${finalAttrs.version}";
    license = lib.licenses.gpl3Only;
    mainProgram = "pinepods-api";
    platforms = lib.platforms.linux;
  };
})
