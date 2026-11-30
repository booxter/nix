{
  buildGoModule,
  lib,
}:
buildGoModule {
  pname = "qosctl";
  version = "0.1.0";

  src = ./.;
  vendorHash = "sha256-1UYvnX51YXyQWIT0T0nF8w1fz0WL2R2+SQINVy+ZFow=";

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
