{ pkgs, ... }:
let
  inherit (pkgs) lib;
  writer = import ../../common/_mixins/observability/loki-writer.nix {
    client = {
      writeUrl = "https://receiver:10443/loki/api/v1/push";
      serverName = "ingest.test";
      trustedCaCertificate = "${pki}/ca.crt";
    };
    certificatePath = "${pki}/logs.crt";
    keyPath = "${pki}/logs.key";
  };
  pki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "ingest.test";
    clients = {
      logs = "loki.srvarr";
      renewed = "loki.srvarr";
      traces = "tempo.srvarr";
      unrelated = "prometheus-node-scraper";
      unknown = "loki.unknown";
    };
  };
in
pkgs.testers.runNixOSTest {
  name = "telemetry-ingestion";
  containers = {
    receiver = {
      imports = [
        ../../nixos/_mixins/observability/ingestion.nix
        ../../nixos/_mixins/observability/loki/server.nix
        ../../nixos/_mixins/observability/tempo
      ];
      options.host = {
        observability.server = lib.mkOption { default = { }; };
        realm = lib.mkOption { default = "home"; };
        web.services = lib.mkOption { type = lib.types.attrs; };
        pki.authority.rootCaCertificate = lib.mkOption { default = "${pki}/ca.crt"; };
        pki.clients = lib.mkOption { type = lib.types.attrs; };
        observability.prometheusEndpoints = lib.mkOption { type = lib.types.attrs; };
      };
      config = {
        _module.args.fleetInventory.hosts.srvarr.realm = "home";
        services.nginx = {
          enable = true;
          virtualHosts = lib.genAttrs [ "internal-https-loki" "internal-https-tempo" ] (name: {
            serverName = "ingest.test";
            onlySSL = true;
            listen = [
              {
                addr = "127.0.0.1";
                port = if name == "internal-https-loki" then 10444 else 11444;
                ssl = true;
              }
            ];
            sslCertificate = "${pki}/server.crt";
            sslCertificateKey = "${pki}/server.key";
          });
        };
      };
    };
    producer = {
      environment.systemPackages = [ pkgs.netcat-openbsd ];
      services.alloy.enable = true;
      systemd.tmpfiles.rules = [ "f /run/sample.log 0644 root root -" ];
      environment.etc."alloy/logs.alloy".text = ''
        ${writer}
        loki.source.file "test" {
          targets = [{ "__path__" = "/run/sample.log", "job" = "retry" }]
          forward_to = [loki.write.default.receiver]
        }
      '';
    };
  };
  testScript = ''
    import json
    import shlex
    import time

    start_all()
    receiver.wait_for_unit("nginx.service", timeout=30)
    producer.wait_for_unit("multi-user.target")
    for port in [3100, 3200]:
        receiver.wait_until_succeeds(f"curl -fsS http://127.0.0.1:{port}/ready", timeout=120)
    for port in [3100, 3200, 4319, 9095, 9096]:
        producer.fail(f"nc -zw2 receiver {port}")

    def request(port, path, role, method="POST", data=None):
        curl = f"curl -sS --cacert ${pki}/ca.crt --connect-to ingest.test:{port}:receiver:{port}"
        if role:
            curl += f" --cert ${pki}/{role}.crt --key ${pki}/{role}.key"
        curl += f" -X {method} --path-as-is https://ingest.test:{port}{path}"
        curl += " -H 'Content-Type: application/json' -o /dev/null -w '%{http_code}'"
        if data is not None:
            curl += " --data " + shlex.quote(json.dumps(data))
        return int(producer.succeed(curl))

    push = "/loki/api/v1/push"
    trace = "/v1/traces"
    for port, path, valid, wrong in [(10443, push, "logs", "traces"), (11443, trace, "traces", "logs")]:
        for role in [None, wrong, "unrelated", "unknown"]:
            assert request(port, path, role) in [400, 403]
        assert request(port, path, valid, "GET") == 405
        for other in ["/ready", "/metrics", "/loki/api/v1/labels", "/api/search", path + "/", "/.." + path, path + "?query=1"]:
            assert request(port, other, valid) in [400, 404], other

    for role in ["logs", "renewed"]:
        batch = {"streams": [{"stream": {"host": "claimed", "job": "fixture"},
                              "values": [[str(time.time_ns()), role]]}]}
        assert request(10443, push, role, data=batch) == 204
    query = "curl -fsSG http://127.0.0.1:3100/loki/api/v1/query_range --data-urlencode 'query={job=\"fixture\"}'"
    receiver.wait_until_succeeds(query + " | grep renewed")
    streams = json.loads(receiver.succeed(query))["data"]["result"]
    assert streams[0]["stream"]["host"] == "claimed"

    receiver.succeed("systemctl stop nginx")
    producer.succeed("echo delivery-canary >> /run/sample.log")
    counters = "curl -fsS http://127.0.0.1:12345/metrics | grep '^loki_'"
    try:
        producer.wait_until_succeeds(counters + " | grep -E 'retries_total.* [1-9]'", timeout=20)
    except Exception:
        print(producer.succeed(counters))
        raise
    receiver.succeed("systemctl start nginx")
    receiver.wait_until_succeeds(query.replace("fixture", "retry") + " | grep delivery-canary", timeout=45)

    trace_id = "abcdef0123456789abcdef0123456789"
    now = time.time_ns()
    span = {"traceId": trace_id, "spanId": "0123456789abcdef", "name": "fixture",
            "startTimeUnixNano": str(now - 1000000), "endTimeUnixNano": str(now)}
    batch = {"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}
    assert request(11443, trace, "traces", data=batch) == 200
    receiver.wait_until_succeeds(f"curl -fsS -H 'Accept: application/json' http://127.0.0.1:3200/api/traces/{trace_id} | grep fixture")

    for port, path, role in [(10443, push, "logs"), (11443, trace, "traces")]:
        client = (
            f"curl -sS --cacert ${pki}/ca.crt --connect-to ingest.test:{port}:receiver:{port} "
            f"--cert ${pki}/{role}.crt --key ${pki}/{role}.key "
            "-H 'Content-Type: application/json' -w '%{http_code} ' "
        )
        url = f"https://ingest.test:{port}{path}"
        producer.succeed("truncate -s 4194305 /tmp/large")
        assert int(producer.succeed(client + "-o /dev/null --data-binary @/tmp/large " + url)) == 413
        # Use a single curl process so process startup cannot throttle the burst.
        statuses = producer.succeed(client + "--parallel -d '{}' " + " ".join([url + " -o /dev/null"] * 120))
        assert "429" in statuses.split(), statuses
  '';
}
