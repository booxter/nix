{ inputs, pkgs, ... }:
let
  inherit (pkgs) lib;
  python = pkgs.python3.withPackages (p: [ p.mcp ]);
  requestCanary = pkgs.writeText "request-canary.py" ''
    import asyncio
    from mcp import Client

    async def main():
        async with Client("http://127.0.0.1:8000/mcp", mode="legacy") as client:
            result = await client.call_tool("exec", {"cwd": "/tmp", "argv": ["echo", "private-shell-canary"]})
            assert result.structured_content["stdout"] == "private-shell-canary\n"

    asyncio.run(main())
  '';
  site =
    (lib.evalModules {
      modules = [
        ../../common/_mixins/site/options.nix
        ../../common/_mixins/site/home.nix
      ];
    }).config.host.site;
  atticServers = import ../../inventory/attic.nix { inherit lib; };
  cache = atticServers.beast.caches.github;
  cacheHost = lib.removePrefix "https://" cache.endpoint;
  cachePki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = cacheHost;
  };
  cachePath = pkgs.runCommand "public-substitute" { } ''
    echo cached > "$out"
  '';
  policy = import ../../inventory/firewall.nix { inherit atticServers site; };
  inherit (site.networks) agents;
  monitor = site.lan.reservations.fana.address;
  zoltar = agents.reservations.zoltar.address;
  gateway = agents.gateway.address;
  pki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "ingest.test";
    clients = {
      scraper = "prometheus-node-scraper";
      writer = "loki.agent";
    };
  };
  devices = {
    Internal = "eth1";
    ${policy.networks.agents.zone} = "eth2";
    External = "eth3";
  };
  ports = values: lib.concatMapStringsSep ", " toString values;
  rule =
    flow:
    let
      inherit (flow) source destination protocol;
      output = lib.optionalString (
        destination.zone != "Gateway"
      ) ''oifname "${devices.${destination.zone}}"'';
    in
    ''iifname "${devices.${source.zone}}" ${output} ip saddr ${source.address} ip daddr ${destination.address} ${protocol} dport { ${ports flow.ports} } accept'';
  rules =
    local:
    lib.concatMapStringsSep "\n" rule (
      builtins.filter (flow: (flow.destination.zone == "Gateway") == local) policy.allowNew
    );
  listeners =
    numbers:
    lib.genAttrs (map toString numbers) (port: {
      wantedBy = [ "multi-user.target" ];
      serviceConfig.ExecStart = "${pkgs.socat}/bin/socat TCP6-LISTEN:${port},ipv6only=0,reuseaddr,fork EXEC:${pkgs.coreutils}/bin/cat";
    });
  lanGateway = site.lan.gateway.address;
  admin = site.lan.reservations.beast.address;
  public = "11.0.0.2";
  interface = address: prefixLength: { ipv4.addresses = [ { inherit address prefixLength; } ]; };
  host = vlan: address: prefix: via: {
    virtualisation.vlans = [ vlan ];
    networking.interfaces.eth1 = interface address prefix;
    networking.defaultGateway = {
      address = via;
      interface = "eth1";
    };
  };
in
pkgs.testers.runNixOSTest {
  name = "zoltar-network";
  node.specialArgs = { inherit inputs; };
  defaults = {
    networking.useDHCP = false;
    networking.firewall.enable = lib.mkDefault false;
    environment.systemPackages = [ pkgs.netcat-openbsd ];
  };
  nodes = {
    router = {
      virtualisation.vlans = [
        1
        2
        3
      ];
      networking.interfaces = {
        eth1 = interface lanGateway 16;
        eth2 = interface gateway 24;
        eth3 = interface "11.0.0.1" 24;
      };
      boot.kernel.sysctl = {
        "net.ipv4.ip_forward" = 1;
        "net.ipv6.conf.all.forwarding" = 1;
      };
      systemd.services = listeners [
        443
        53
      ];
      networking.nftables = {
        enable = true;
        tables.gateway = {
          family = "inet";
          content = ''
            chain prerouting {
              type nat hook prerouting priority dstnat;
              iifname "eth2" ip daddr 11.0.0.3 tcp dport 443 dnat ip to ${admin}
            }
            chain input {
              type filter hook input priority filter; policy accept;
              ct state established accept
              iifname "eth2" udp sport ${toString policy.dhcp.client} udp dport ${toString policy.dhcp.server} accept
              ${rules true}
              iifname "eth2" drop
            }
            chain forward {
              type filter hook forward priority filter; policy drop;
              ct state established accept
              ${rules false}
              iifname "eth2" ip daddr { ${lib.concatStringsSep ", " policy.nonPublic} } drop
              iifname "eth2" oifname "eth3" ip saddr { ${lib.concatStringsSep ", " policy.networks.agents.internet} } accept
            }
          '';
        };
      };
    };
    operator = {
      imports = [ (host 1 admin 16 lanGateway) ];
      systemd.services = listeners [ 443 ];
      virtualisation.additionalPaths = [ cachePath ];
      environment.systemPackages = [ pkgs.attic-client ];
      services.atticd = {
        enable = true;
        package = pkgs.attic-server-gc;
        environmentFile = pkgs.writeText "atticd-test.env" ''
          ATTIC_SERVER_TOKEN_HS256_SECRET_BASE64=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
        '';
        settings.listen = "127.0.0.1:8082";
      };
      services.nginx = {
        enable = true;
        recommendedProxySettings = true;
        virtualHosts.reader =
          import ../../common/_mixins/attic/reader.nix {
            hostName = cacheHost;
            port = cache.readOnlyPort;
            upstream = "http://127.0.0.1:8082";
          }
          // {
            sslCertificate = "${cachePki}/server.crt";
            sslCertificateKey = "${cachePki}/server.key";
          };
      };
    };
    fana = host 1 monitor 16 lanGateway // {
      imports = [
        (import ./lib/telemetry-receiver.nix {
          inherit pki;
          producer = "agent";
        })
      ];
      virtualisation.memorySize = 2048;
      systemd.services = listeners [ 443 ];
    };
    internet = host 3 public 24 "11.0.0.1" // {
      systemd.services = listeners [ 443 ];
    };
    agent = {
      imports = [
        (host 2 zoltar 24 gateway)
        (import ./lib/zoltar-observability.nix { inherit inputs pki monitor; })
        ../../nixos/_mixins/observability/loki/client.nix
        ../../nixos/zoltar/services.nix
        ../../nixos/zoltar/context.nix
      ];
      options.host = {
        pki.clients = lib.mkOption { type = lib.types.attrsOf lib.types.anything; };
        observability.loki.client = lib.mkOption { type = lib.types.attrs; };
      };
      config = {
        virtualisation.memorySize = 2048;
        services.openssh.enable = true;
        networking.hosts.${admin} = [ cacheHost ];
        security.pki.certificateFiles = [ "${cachePki}/ca.crt" ];
        networking.firewall.enable = true;
        services.avahi.settings.server.host-name = "agent";
        host.observability.loki.client = {
          writeUrl = "https://${monitor}:10443/loki/api/v1/push";
          serverName = "ingest.test";
          trustedCaCertificate = "${pki}/ca.crt";
        };
        host.pki.clients.loki.materializations.default = {
          certificatePath = "${pki}/writer.crt";
          keyPath = "${pki}/writer.key";
        };
      };
    };
  };
  testScript = ''
    import json
    import shlex

    start_all()
    for machine in machines:
        machine.wait_for_unit("multi-user.target")
    agent.wait_until_succeeds("test -f /run/polled", timeout=60)
    fana.wait_until_succeeds("curl -fsS http://127.0.0.1:3100/ready", timeout=120)

    def request(address, port, role, path):
        return (
            f"curl -fsS --max-time 4 --cacert ${pki}/ca.crt --cert ${pki}/{role}.crt "
            f"--key ${pki}/{role}.key --resolve ingest.test:{port}:{address} https://ingest.test:{port}{path}"
        )

    def connect(address, port):
        return f"nc -zw2 {address} {port}"

    with subtest("Zoltar can pull signed substitutes only from the public cache"):
        operator.wait_for_open_port(8082)
        operator.wait_for_unit("nginx")
        operator.succeed(
            "cd /tmp && attic login local http://127.0.0.1:8082 "
            "$(atticd-atticadm make-token --sub test --validity '5 minutes' "
            "--pull '*' --push '*' --create-cache '*')",
            "attic cache create github --public",
            "attic cache create default --public",
            "curl -fsS http://127.0.0.1:8082/default/nix-cache-info",
            "attic push github ${cachePath}",
        )
        metadata = operator.succeed("curl -fsS http://127.0.0.1:8082/_api/v1/cache-config/github")
        key = json.loads(metadata)["public_key"]
        reader = "${cache.endpoint}:${toString cache.readOnlyPort}"
        fetch = f"nix-store --store /tmp/client --option substituters {reader}/github --realise ${cachePath}"
        agent.fail(fetch)
        agent.succeed(f"{fetch} --option trusted-public-keys {shlex.quote(key)}")
        assert agent.succeed("cat /tmp/client${cachePath}").strip() == "cached"

        agent.succeed(f"curl -fsSI {reader}/github/nix-cache-info")
        agent.fail(f"curl -fsS {reader}/default/nix-cache-info")
        agent.fail(f"curl -fsS {reader}/_api/v1/cache-config/github")
        agent.fail(f"curl -fsS -H 'Host: attic.home.arpa' {reader}/github/nix-cache-info")
        status = agent.succeed(f"curl -sS -o /dev/null -w '%{{http_code}}' -X PUT {reader}/github/nix-cache-info")
        assert status.strip() == "403"

    def verify():
        operator.succeed("ssh-keyscan -T 4 -t ed25519 ${zoltar} | grep ssh-ed25519")
        agent.succeed(connect("${gateway}", 53), connect("${public}", 443))
        agent.fail(request("${monitor}", 10443, "writer", "/loki/api/v1/labels"))
        agent.fail(connect("${monitor}", 3100))
        agent.fail(connect("${monitor}", 11443))
        for port in [9100, 13232, 18443]:
            scrape = request("${zoltar}", port, "scraper", "/metrics")
            fana.succeed(scrape + " | grep '^# HELP' > /dev/null")
            fana.fail(request("${zoltar}", port, "writer", "/metrics"))
            operator.fail(connect("${zoltar}", port))

        # The tunnel's other HTTP endpoints must stay on loopback.
        for path in ["/", "/healthz", "/mcp", "/metrics/other"]:
            fana.fail(request("${zoltar}", 18443, "scraper", path))
        fana.fail("curl -fsS --cacert ${pki}/ca.crt --resolve ingest.test:18443:${zoltar} https://ingest.test:18443/metrics")

        for target in ["${monitor}", "${admin}", "${gateway}", "11.0.0.3"]:
            agent.fail(connect(target, 443))
        internet.fail(connect("${zoltar}", 22))
        agent.fail(connect("fd00:1::2", 443))

    router.succeed("ip -6 addr add fd00:1::1/64 dev eth1 nodad", "ip -6 addr add fd00:2::1/64 dev eth2 nodad")
    operator.succeed("ip -6 addr add fd00:1::2/64 dev eth1 nodad", "ip -6 route add fd00:2::/64 via fd00:1::1")
    agent.succeed("ip -6 addr add fd00:2::2/64 dev eth1 nodad", "ip -6 route add fd00:1::/64 via fd00:2::1")
    router.succeed(connect("fd00:1::2", 443), connect("${admin}", 443), connect("${monitor}", 443))
    operator.succeed(connect("${lanGateway}", 443))
    verify()
    agent.succeed("nft flush ruleset", "test -z \"$(nft list ruleset)\"")
    verify()
    def logs(pattern):
        selector = '{host="agent"} |~ ' + json.dumps(pattern)
        return "curl -fsSG http://127.0.0.1:3100/loki/api/v1/query_range --data-urlencode " + shlex.quote("query=" + selector)

    agent.succeed("${python}/bin/python ${requestCanary}", "logger routed-delivery-canary")
    fana.wait_until_succeeds(logs("routed-delivery-canary") + " | grep -F routed-delivery-canary", timeout=90)
    fana.wait_until_succeeds(logs("POST /mcp") + " | grep -F 'POST /mcp'", timeout=90)
    private = json.loads(fana.succeed(logs("private-shell-canary|first-key")))
    assert private["data"]["result"] == []
  '';
}
