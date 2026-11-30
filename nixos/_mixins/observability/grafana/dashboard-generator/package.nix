{
  buildGoModule,
  lib,
}:
buildGoModule {
  pname = "grafana-dashboards";
  version = "0.1.0";

  src = ./.;

  vendorHash = "sha256-UTyM336WvF7QeOnTaKKfLQYzyodhk+UXWxvIsUjea/I=";

  subPackages = [ "cmd/grafana-dashboards" ];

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

  meta = {
    description = "Generate Grafana dashboards from evaluated host configuration";
    license = lib.licenses.mit;
    mainProgram = "grafana-dashboards";
    platforms = lib.platforms.linux ++ lib.platforms.darwin;
  };
}
