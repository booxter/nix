# ruff: noqa: F821
# NixOS test-driver globals are supplied at evaluation.

import json
import shlex
from datetime import timedelta


def probe(argv):
    request = json.dumps(argv)
    client.succeed(f"printf %s {shlex.quote(request)} > /run/vpn-test/request.json")
    status, _ = client.execute("systemctl start probe.service")
    assert status == 0, client.succeed("journalctl -u probe.service --no-pager -n 40")
    return json.loads(client.succeed("cat /run/vpn-test/result.json"))


def curl(address, port=80):
    host = f"[{address}]" if ":" in address else address
    return ["curl", "--noproxy", "*", "-fsS", "--max-time", "2", f"http://{host}:{port}/"]


def dns(resolver, tcp=False, name="vpn.test"):
    return [
        "dig",
        "+short",
        "+time=1",
        "+tries=1",
        *(["+tcp"] if tcp else []),
        f"@{resolver}",
        name,
        "A",
    ]


def succeeds(argv, expected):
    result = probe(argv)
    assert result["status"] == 0 and result["stdout"].strip() == expected, result


def blocked(argv):
    result = probe(argv)
    assert result["status"] != 0, result


def wait_for_tunnel():
    def connected(_):
        result = probe(curl("10.100.1.1"))
        if result["status"] != 0:
            return False

        assert result["stdout"].strip() == "10.100.0.2", result
        return True

    retry(connected, timeout=timedelta(seconds=30))


def udp(machine, port):
    command = shlex.join(["socat", "-T", "1", "-", f"UDP:10.100.0.2:{port},bind=10.100.1.1"])
    return machine.succeed(f"printf 'forwarded\\n' | {command}").strip()


def forwarded_http(port):
    return shlex.join([*curl("10.100.0.2", port), "--interface", "10.100.1.1"])


def wait_for_clients():
    for service in [
        "vpn-wg-bridge-access",
        "http-8080",
        "http-8081",
        "http-8082",
        "http-8083",
        "udp-8082",
        "udp-8083",
    ]:
        client.wait_for_unit(f"{service}.service")
    client.wait_until_succeeds(shlex.join(curl("192.168.15.1", 8080)))


def start_capture():
    peer.succeed("rm -f /run/leaks.pcap", "systemctl start leak-monitor.service")
    peer.wait_until_succeeds("test -s /run/leaks.pcap")


def finish_capture():
    peer.succeed("systemctl stop leak-monitor.service")
    return peer.succeed("tcpdump -n -r /run/leaks.pcap 2>/dev/null")


start_all()
peer.wait_for_unit("wireguard-wg0.service")
peer.wait_for_unit("nginx.service")
peer.wait_for_open_port(80)
peer.wait_for_unit("dnsmasq.service")
wait_for_clients()

start_capture()
with subtest("the host can reach the LAN and fallback destinations"):
    for address in ["192.168.1.2", "10.100.1.1", "fd00:1::2", "fd00:101::1"]:
        client.succeed(shlex.join(curl(address)))
    for resolver in ["192.168.1.2", "fd00:1::2", "10.100.0.1", "fd00:100::1"]:
        for tcp in [False, True]:
            assert client.succeed(shlex.join(dns(resolver, tcp))).strip() == "10.100.1.1"
    # Host NSS lookups work, but services must not use the host NSCD socket.
    client.succeed("getent ahostsv4 lookup.test")
    packets = finish_capture()
    assert ".80:" in packets and ".53:" in packets, packets

start_capture()

with subtest("confined IPv4 and IPv6 traffic uses a working WireGuard tunnel"):
    succeeds(curl("10.100.1.1"), "10.100.0.2")
    succeeds(curl("fd00:101::1"), "fd00:100::2")

with subtest("service DNS uses the tunnel even when a bridge route exists"):
    for resolver in ["10.100.0.1", "fd00:100::1"]:
        for tcp in [False, True]:
            succeeds(dns(resolver, tcp), "10.100.1.1")
    result = probe(["getent", "ahostsv4", "vpn.test"])
    assert result["status"] == 0 and "10.100.1.1" in result["stdout"], result

with subtest("ingress permission does not permit new LAN connections or UDP DNS"):
    for address in ["192.168.1.2", "fd00:1::2"]:
        blocked(curl(address))
    for resolver in ["192.168.1.2", "fd00:1::2"]:
        blocked(dns(resolver))

with subtest("only the declared bridge TCP port is reachable from the host"):
    assert client.succeed(shlex.join(curl("192.168.15.1", 8080))).strip() == "confined"
    client.fail(shlex.join(curl("192.168.15.1", 8081)))
    # Both listeners exist; an external source cannot use the host exception.
    client.succeed("ip netns exec wg curl -fsS http://127.0.0.1:8081/")
    peer.fail(shlex.join(curl("192.168.15.1", 8080)))
    # Temporarily open the same path to prove routing and host forwarding work.
    rule = "-s 192.168.1.2 -p tcp --dport 8080 -j ACCEPT"
    client.succeed(f"ip netns exec wg iptables -I INPUT 1 {rule}")
    peer.succeed(shlex.join(curl("192.168.15.1", 8080)))
    client.succeed(f"ip netns exec wg iptables -D INPUT {rule}")

with subtest("namespace reload preserves bridge access and isolation"):
    client.succeed("systemctl reload wg.service")
    assert client.succeed(shlex.join(curl("192.168.15.1", 8080))).strip() == "confined"
    client.fail(shlex.join(curl("192.168.15.1", 8081)))
    peer.fail(shlex.join(curl("192.168.15.1", 8080)))
    succeeds(curl("10.100.1.1"), "10.100.0.2")
    blocked(curl("192.168.1.2"))

with subtest("VPN forwarded ports accept only their declared protocol"):
    # Model an Internet source distinct from the DNS server's bridge route.
    assert peer.succeed(forwarded_http(8082)).strip() == "confined"
    assert udp(peer, 8083) == "forwarded"
    peer.fail(forwarded_http(8083))
    assert udp(peer, 8082) == ""
    # The blocked listeners work locally, so missing servers cannot pass the test.
    client.succeed("ip netns exec wg curl -fsS http://127.0.0.1:8083/")
    assert (
        client.succeed(
            "printf 'local\\n' | ip netns exec wg socat -T 1 - UDP:127.0.0.1:8082"
        ).strip()
        == "local"
    )

with subtest("an unreachable VPN peer leaves clients confined"):
    peer.succeed("ip link set wg0 down")
    for address in ["10.100.1.1", "fd00:101::1"]:
        blocked(curl(address))
    blocked(["getent", "ahostsv4", "lookup.test"])
    client.succeed("systemctl is-active http-8080.service")
    peer.succeed("ip link set wg0 up")
    wait_for_tunnel()

with subtest("a lost tunnel cannot fall back to a usable host route"):
    client.succeed(
        "ip -n wg link set wg0 down",
        "ip -n wg route replace default via 192.168.15.5",
        "ip -6 -n wg route replace default via fd93:9701:1d00::1",
        "ip -n wg route flush table 51820",
        "ip -6 -n wg route flush table 51820",
    )
    for address in ["10.100.1.1", "fd00:101::1"]:
        blocked(curl(address))
    for resolver in ["10.100.0.1", "fd00:100::1"]:
        for tcp in [False, True]:
            blocked(dns(resolver, tcp))

with subtest("no plaintext HTTP or DNS reached the LAN"):
    packets = finish_capture()
    assert packets == "", packets

with subtest("namespace restart restores clients and bridge rules"):
    client.succeed("systemctl restart wg.service")
    wait_for_clients()
    succeeds(curl("10.100.1.1"), "10.100.0.2")
    succeeds(dns("10.100.0.1"), "10.100.1.1")
    client.fail(shlex.join(curl("192.168.15.1", 8081)))

with subtest("stopping the namespace stops clients and access"):
    client.succeed("systemctl stop wg.service")
    for service in ["http-8080", "udp-8083", "vpn-wg-bridge-access"]:
        client.wait_until_fails(f"systemctl is-active {service}.service")
    client.fail(shlex.join(curl("192.168.15.1", 8080)))

with subtest("namespace startup failure cannot start an unconfined client"):
    client.succeed("mv /etc/wireguard.conf /etc/wireguard.conf.saved")
    client.fail("systemctl start http-8080.service")
    client.fail("systemctl is-active http-8080.service")
    client.succeed("mv /etc/wireguard.conf.saved /etc/wireguard.conf")

with subtest("clients can start again after the configuration is restored"):
    # Explicitly starting the clients matches normal systemd start semantics.
    client.succeed("systemctl start http-8080.service vpn-wg-bridge-access.service")
    client.wait_until_succeeds(shlex.join(curl("192.168.15.1", 8080)))
    succeeds(curl("10.100.1.1"), "10.100.0.2")
