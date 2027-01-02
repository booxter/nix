from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

import pytest
from unifi_sync import firewall
from unifi_sync.controller import publish, verify
from unifi_sync.errors import UnifiError
from unifi_sync.isolation import ZONE, Segment, network_plan, zones

SEGMENT = Segment.model_validate(
    {
        "vlan": 84,
        "gateway": "10.84.0.1",
        "cidr": "10.84.0.0/24",
        "pool": {"start": "10.84.0.100", "end": "10.84.0.199"},
        "domain": "home.arpa",
    }
)


class Controller:
    def __init__(self):
        self.policies = {}
        self.orders = {}
        self.deny_writes = False
        self.zones = {
            name: {
                "id": name,
                "name": name,
                "networkIds": [],
                "metadata": {"origin": "SYSTEM_DEFINED"},
            }
            for name in ("Gateway", "Internal", "External", "Vpn")
        }
        self.zones["Internal"]["networkIds"] = ["lan"]
        self.networks = {
            "lan": {
                "id": "lan",
                "name": "Default",
                "zoneId": "Internal",
                "default": True,
                "vlanId": 1,
                "metadata": {"origin": "SYSTEM_DEFINED"},
                "ipv4Configuration": {"hostIpAddress": "192.168.0.1", "prefixLength": 16},
            }
        }

    def list_all(self, path):
        if path == "dns/policies":
            return [
                {
                    "type": "A_RECORD",
                    "domain": "zoltar.home.arpa",
                    "enabled": True,
                    "ipv4Address": "10.84.0.10",
                }
            ]
        if path == "firewall/policies":
            return deepcopy(list(self.policies.values()))
        return deepcopy(
            list({"networks": self.networks, "firewall/zones": self.zones}[path].values())
        )

    def order(self, path):
        query = parse_qs(urlsplit(path).query)
        pair = (query["sourceFirewallZoneId"][0], query["destinationFirewallZoneId"][0])
        return self.orders.setdefault(pair, {"beforeSystemDefined": [], "afterSystemDefined": []})

    def read(self, path):
        if path.startswith("firewall/policies/ordering?"):
            return {"orderedFirewallPolicyIds": deepcopy(self.order(path))}
        return deepcopy(self.networks[path.split("/")[1]])

    def write(self, method, path, body):
        metadata = {"origin": "USER_DEFINED"}
        if path == "firewall/zones":
            self.zones[ZONE] = {**body, "id": "zone", "metadata": metadata}
        elif path.startswith("firewall/policies/ordering?"):
            self.order(path).update(body["orderedFirewallPolicyIds"])
        elif path.startswith("firewall/policies"):
            if self.deny_writes:
                raise UnifiError("denied")
            if method == "POST":
                key = str(len(self.policies))
                pair = (body["source"]["zoneId"], body["destination"]["zoneId"])
                self.orders[pair]["afterSystemDefined"].append(key)
            else:
                key = path.split("/")[-1]
            self.policies[key] = {**body, "id": key, "metadata": metadata}
        elif path in ("networks", "networks/agent"):
            self.networks["agent"] = {**body, "id": "agent", "metadata": metadata, "default": False}
            self.zones[ZONE]["networkIds"] = ["agent"]
        else:
            raise AssertionError(path)


def plan(site):
    return network_plan(site, SEGMENT, zones(site).get(ZONE))


def test_network_creation_and_drift():
    site = Controller()
    original = deepcopy(site.networks["lan"])
    while changes := plan(site):
        change = changes[0]
        site.write(change.method, change.path, change.body)
        if "agent" in site.networks:
            break
    assert plan(site) == []
    agent = site.networks["agent"]
    assert agent["zoneId"] == "zone"
    assert (
        agent["ipv4Configuration"]["dhcpConfiguration"]["ipAddressRange"]["stop"] == "10.84.0.199"
    )
    agent["ipv6Configuration"] = {"enabled": True}
    [repair] = plan(site)
    site.write(repair.method, repair.path, repair.body)
    assert plan(site) == []
    assert site.networks["lan"] == original
    site.zones[ZONE]["networkIds"].append("lan")
    with pytest.raises(UnifiError, match="membership"):
        plan(site)


def test_refuse_vlan_and_subnet_conflicts():
    site = Controller()
    site.networks["lan"]["vlanId"] = 84
    with pytest.raises(UnifiError, match="VLAN"):
        plan(site)
    site.networks["lan"]["vlanId"] = 1
    site.networks["lan"]["ipv4Configuration"]["hostIpAddress"] = "10.84.0.1"
    with pytest.raises(UnifiError, match="subnet"):
        plan(site)


POLICY = firewall.Policy.model_validate(
    {
        **SEGMENT.model_dump(),
        "hostname": "zoltar",
        "mac": "bc:24:11:84:00:10",
        "site": "default",
        "baseUrl": "https://controller.invalid",
        "workstation": "10.84.0.10",
        "nonPublic": ["10.0.0.0/8", "192.168.0.0/16"],
        "dhcp": {"server": 67, "client": 68},
        "allowNew": [
            {
                "name": "operator",
                "source": {"zone": "Internal", "address": "192.168.0.0/16"},
                "destination": {"zone": "Agents", "address": "10.84.0.10"},
                "ports": [22],
                "protocol": "tcp",
            }
        ],
    }
)


def test_firewall_before_network_and_retry():
    site = Controller()
    assert firewall.plan(site, POLICY)
    assert ZONE not in site.zones
    site.deny_writes = True
    with pytest.raises(UnifiError, match="denied"):
        firewall.apply(site, POLICY)
    assert "agent" not in site.networks
    site.deny_writes = False
    firewall.apply(site, POLICY)
    assert not firewall.plan(site, POLICY)
    assert site.networks["agent"]["zoneId"] == "zone"
    for order in site.orders.values():
        keys = order["beforeSystemDefined"]
        assert site.policies[keys[-1]]["action"]["type"] == "BLOCK"
    keys = site.orders["Internal", "zone"]["beforeSystemDefined"]
    ssh = site.policies[keys[0]]
    assert ssh["connectionStateFilter"] == ["NEW"]
    ssh["connectionStateFilter"] = ["INVALID"]
    keys.reverse()
    assert firewall.plan(site, POLICY)
    firewall.apply(site, POLICY)
    assert not firewall.plan(site, POLICY)


def test_acknowledged_but_missing_zone_blocks_followup_writes():
    class LostZone(Controller):
        def write(self, method, path, body):
            if path != "firewall/zones":
                raise AssertionError("attempted a write without an agent zone")

    with pytest.raises(UnifiError, match="readback"):
        firewall.apply(LostZone(), POLICY)


def test_verification_preserves_last_success_on_drift(tmp_path):
    site = Controller()
    firewall.apply(site, POLICY)
    clients = [
        {
            "mac": POLICY.mac,
            "fixed_ip": str(POLICY.workstation),
            "use_fixedip": True,
            "network_id": "legacy-agent",
        }
    ]
    legacy = [
        {"_id": "legacy-agent", "name": "Nix Agents VLAN", "vlan": 84, "ip_subnet": "10.84.0.1/24"}
    ]
    assert verify(site, POLICY, clients, legacy) == set()
    publish(tmp_path, set())
    verified = (tmp_path / "verified.prom").read_text()
    assert "workstation_isolation_success_seconds" in verified
    order = site.orders["Vpn", "zone"]["beforeSystemDefined"]
    del site.policies[order.pop()]
    failures = verify(site, POLICY, [], legacy)
    assert failures == {"rules", "reservation"}
    publish(tmp_path, failures)
    assert (tmp_path / "verified.prom").read_text() == verified
    assert 'category="rules"} 1' in (tmp_path / "isolation.prom").read_text()


def test_shadows_and_stale_rules_block_without_deleting_admin_policies():
    site = Controller()
    firewall.apply(site, POLICY)
    order = site.orders["Internal", "zone"]
    for name in ["first", "second"]:
        rule = site.policies[order["beforeSystemDefined"][0]]
        site.policies[name] = {**rule, "name": name, "id": name}
        order["afterSystemDefined"].append(name)
    order["beforeSystemDefined"].reverse()
    firewall.apply(site, POLICY)
    assert order["afterSystemDefined"] == ["first", "second"]
    order["beforeSystemDefined"].insert(0, order["afterSystemDefined"].pop())
    with pytest.raises(UnifiError, match="shadow"):
        firewall.apply(site, POLICY)
    site.policies["first"]["name"] = "nix-agents/obsolete"
    with pytest.raises(UnifiError, match="stale"):
        firewall.plan(site, POLICY)
