{
  buildGoModule,
  lib,
  makeWrapper,
  openssh,
}:
buildGoModule {
  pname = "seerr-tools";
  version = "0.1.0";

  src = ./.;

  vendorHash = "sha256-xtkRFRgyd0Owyy+UT+Gqy9ql4WN+z54hrDCZMXQd2Gc=";

  subPackages = [ "cmd/seerr-request-storage" ];

  nativeBuildInputs = [ makeWrapper ];

  postInstall = ''
    wrapProgram $out/bin/seerr-request-storage \
      --prefix PATH : ${lib.makeBinPath [ openssh ]}
  '';

  preCheck = ''
    unformatted="$(gofmt -l .)"
    if test -n "$unformatted"; then
      gofmt -d . >&2
      exit 1
    fi
    go vet ./...
  '';
  checkPhase = ''
    runHook preCheck
    go test ./... -cover
    runHook postCheck
  '';

  __darwinAllowLocalNetworking = true;

  meta = {
    mainProgram = "seerr-request-storage";
    description = "Report storage used by Seerr requests";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux ++ lib.platforms.darwin;
  };
}
