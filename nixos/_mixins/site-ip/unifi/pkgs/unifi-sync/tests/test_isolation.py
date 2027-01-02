from copy import deepcopy

import pytest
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
        return deepcopy(
            list({"networks": self.networks, "firewall/zones": self.zones}[path].values())
        )

    def read(self, path):
        return deepcopy(self.networks[path.split("/")[1]])

    def write(self, method, path, body):
        metadata = {"origin": "USER_DEFINED"}
        if path == "firewall/zones":
            self.zones[ZONE] = {**body, "id": "zone", "metadata": metadata}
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
