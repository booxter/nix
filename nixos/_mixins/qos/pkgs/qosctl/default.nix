{
  buildGoModule,
  lib,
}:
buildGoModule {
  pname = "qosctl";
  version = "0.1.0";

  src = ./.;
  vendorHash = "sha256-i+f3iMH+yuO67CeSIoLmlCzH1CFt71mQL6hapgvlpzQ=";

  subPackages = [ "cmd/qosctl" ];

  preCheck = ''
    unformatted="$(gofmt -l cmd internal)"
    if test -n "$unformatted"; then
      gofmt -d cmd internal >&2
      exit 1
    fi
    go vet ./...
  '';
  checkPhase = ''
    runHook preCheck
    go test ./... -cover
    runHook postCheck
  '';

  meta = {
    description = "Apply named per-interface traffic limits";
    license = lib.licenses.mit;
    mainProgram = "qosctl";
    platforms = lib.platforms.linux;
  };
}
