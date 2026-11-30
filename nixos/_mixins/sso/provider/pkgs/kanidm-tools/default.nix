{
  aws-lc,
  clippy,
  lib,
  makeWrapper,
  nix,
  openssh,
  pkg-config,
  providerInventory ? { },
  rustfmt,
  rustPlatform,
}:
rustPlatform.buildRustPackage {
  pname = "kanidm-tools";
  version = "0.1.0";

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./Cargo.lock
      ./Cargo.toml
      ./src
    ];
  };

  cargoLock.lockFile = ./Cargo.lock;

  RESET_OIDC_SSH = lib.getExe openssh;

  nativeCheckInputs = [
    clippy
    rustfmt
  ];
  nativeBuildInputs = [
    makeWrapper
    pkg-config
  ];
  buildInputs = [ aws-lc ];

  preCheck = ''
    cargo fmt --check
    cargo clippy --all-targets -- -D warnings
  '';
  cargoTestFlags = [
    "--all-targets"
  ];

  postFixup = ''
    wrapProgram "$out/bin/reset-oidc" \
      --prefix PATH : ${lib.makeBinPath [ nix ]} \
      --set RESET_OIDC_PROVIDERS_FILE ${builtins.toFile "sso-providers.json" (builtins.toJSON providerInventory)} \
      --set RESET_OIDC_PROVIDERS_QUERY_FILE ${../../providers-query.nix}
  '';

  meta = {
    description = "Administrative tools for a Kanidm SSO provider";
    license = lib.licenses.mit;
    mainProgram = "reset-oidc";
    platforms = lib.platforms.unix;
  };
}
