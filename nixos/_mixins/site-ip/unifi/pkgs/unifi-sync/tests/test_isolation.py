import json
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

import pytest
from unifi_sync import cli, firewall
from unifi_sync.errors import UnifiError
from unifi_sync.isolation import Segment, network_plan, zones

ZONE = "Nix Agents"
SEGMENT = Segment.model_validate(
    {
        "zone": ZONE,
        "internet": ["10.84.0.10"],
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
            key = "zone" if body["name"] == ZONE else body["name"]
            self.zones[body["name"]] = {**body, "id": key, "metadata": metadata}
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
        elif path == "networks" or path.startswith("networks/"):
            zone = next(z for z in self.zones.values() if z["id"] == body["zoneId"])
            key = "agent" if zone["name"] == ZONE else body["name"]
            self.networks[key] = {**body, "id": key, "metadata": metadata, "default": False}
            zone["networkIds"] = [key]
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
        "networks": [SEGMENT],
        "nonPublic": ["10.0.0.0/8", "192.168.0.0/16"],
        "dhcp": {"server": 67, "client": 68},
        "allowNew": [
            {
                "name": "operator",
                "source": {"zone": "Internal", "address": "192.168.0.0/16"},
                "destination": {"zone": ZONE, "address": "10.84.0.10"},
                "ports": [22],
                "protocol": "tcp",
            }
        ],
    }
)


class SiteClient(Controller):
    """The same VLAN appears under different IDs in the two UniFi APIs."""

    def __init__(self):
        super().__init__()
        self.client = {"_id": "guest", "mac": "bc:24:11:84:00:10"}
        self.records = []

    def list_sites(self):
        return [{"id": "home", "internalReference": "default"}]

    def list_paginated(self, path):
        return self.list_all(path.removeprefix("/integration/v1/sites/home/"))

    def request_json(self, method, path, body=None):
        resource = path.removeprefix("/integration/v1/sites/home/")
        if method == "GET":
            return self.read(resource)
        if resource == "networks":
            assert self.orders["Internal", "zone"]["beforeSystemDefined"]
        self.write(method, resource, body)
        return None

    def list_networks(self):
        if "agent" in self.networks:
            return [{"_id": "legacy", "ip_subnet": "10.84.0.1/24"}]
        return []

    def list_known_clients(self):
        return [self.client.copy()]

    def update_client(self, client_id, payload):
        self.client.update(payload)

    def list_dns_policies(self, site_id):
        return self.records

    def create_dns_policy(self, site_id, payload):
        assert self.client["fixed_ip"] == payload["ipv4Address"]
        self.records.append({"id": "record", **payload})


def site_args():
    config = {
        "baseUrl": "https://controller.invalid",
        "site": "default",
        "firewall": POLICY.model_dump(mode="json"),
        "reservations": [{"hostname": "zoltar", "mac": "bc:24:11:84:00:10", "ip": "10.84.0.10"}],
        "dnsRecords": [
            {
                "type": "A_RECORD",
                "domain": "service.home.arpa",
                "ttlSeconds": 300,
                "ipv4Address": "10.84.0.10",
            }
        ],
    }
    return ["--inventory-json", json.dumps(config)]


def test_site_sync_provisions_and_reuses_the_vlan(capsys):
    site = SiteClient()
    assert cli.main([*site_args(), "--dry-run"], client=site) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["network_changes"] and preview["reservation_changed_count"] == 1
    assert preview["dns_records_update"]["changed_count"] == 1
    assert ZONE not in site.zones and not site.records and "fixed_ip" not in site.client

    site.deny_writes = True
    assert cli.main(site_args(), client=site) == 1
    assert "denied" in capsys.readouterr().err
    assert "agent" not in site.networks and "fixed_ip" not in site.client and not site.records

    site.deny_writes = False
    assert cli.main(site_args(), client=site) == 0
    assert site.client["network_id"] == "legacy"
    assert site.client["local_dns_record_enabled"]
    assert site.client["local_dns_record"] == "zoltar"
    assert site.records[0]["domain"] == "service.home.arpa"
    capsys.readouterr()
    assert cli.main(site_args(), client=site) == 0
    assert json.loads(capsys.readouterr().out)["changed_count"] == 0


def test_failed_reservation_prevents_dns_publication():
    class Denied(SiteClient):
        def update_client(self, client_id, payload):
            raise UnifiError("reservation denied")

    site = Denied()
    assert cli.main(site_args(), client=site) == 1
    assert "agent" in site.networks and not site.records


def test_missing_legacy_network_blocks_reservations_and_dns():
    class Delayed(SiteClient):
        def list_networks(self):
            return []

    site = Delayed()
    assert cli.main(site_args(), client=site) == 1
    assert "agent" in site.networks
    assert "fixed_ip" not in site.client and not site.records


def test_address_conflict_blocks_zone_creation():
    site = SiteClient()
    site.client.update(mac="bc:24:11:84:00:11", use_fixedip=True, fixed_ip="10.84.0.10")
    assert cli.main(site_args(), client=site) == 1
    assert ZONE not in site.zones and not site.records


def test_two_networks_are_isolated_with_independent_internet_access():
    site = Controller()
    guest = Segment.model_validate(
        {
            "zone": "Nix Guests",
            "vlan": 85,
            "gateway": "10.85.0.1",
            "cidr": "10.85.0.0/24",
            "pool": {"start": "10.85.0.100", "end": "10.85.0.199"},
            "domain": "home.arpa",
        }
    )
    policy = POLICY.model_copy(update={"networks": [SEGMENT, guest]})
    firewall.apply(site, POLICY)
    firewall.apply(site, policy)
    assert not firewall.plan(site, policy)

    def actions(source, destination):
        ordered = site.orders[source, destination]["beforeSystemDefined"]
        return [site.policies[key]["action"]["type"] for key in ordered]

    assert actions("zone", "External") == ["ALLOW", "BLOCK"]
    assert actions(guest.zone, "External") == ["BLOCK"]
    assert actions("zone", guest.zone) == ["BLOCK"]
    assert actions(guest.zone, "zone") == ["BLOCK"]
    assert actions("Internal", guest.zone) == ["BLOCK"]
    assert actions("Internal", "zone") == ["ALLOW", "BLOCK"]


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
    assert set(ssh["connectionStateFilter"]) == {"NEW", "ESTABLISHED"}
    ssh["connectionStateFilter"] = ["INVALID"]
    keys.reverse()
    assert firewall.plan(site, POLICY)
    firewall.apply(site, POLICY)
    assert not firewall.plan(site, POLICY)


def test_internet_connections_can_continue_but_only_start_from_the_guest():
    site = Controller()
    firewall.apply(site, POLICY)

    def allowed_states(source, destination):
        keys = site.orders[source, destination]["beforeSystemDefined"]
        return {
            state
            for key in keys
            if site.policies[key]["action"]["type"] == "ALLOW"
            for state in site.policies[key]["connectionStateFilter"]
        }

    assert allowed_states("zone", "External") == {"NEW", "ESTABLISHED"}
    assert allowed_states("External", "zone") == {"ESTABLISHED"}


def test_filter_order_is_irrelevant_but_missing_members_are_repaired():
    site = Controller()
    policy = POLICY.model_copy(deep=True)
    policy.allowNew[0].ports = [22, 443]
    firewall.apply(site, policy)

    destinations = {rule["name"]: rule["destination"] for rule in site.policies.values()}
    ports = destinations["nix-agents/operator"]["trafficFilter"]["portFilter"]["items"]
    subnets = destinations["nix-agents/internet"]["trafficFilter"]["ipAddressFilter"]["items"]
    ports.reverse()
    subnets.reverse()
    assert not firewall.plan(site, policy)

    ports.pop()
    subnets.pop()
    assert len(firewall.apply(site, policy)) == 2
    assert not firewall.plan(site, policy)


def test_zone_membership_can_lag_network_creation():
    class DelayedMembership(Controller):
        def write(self, method, path, body):
            super().write(method, path, body)
            if path == "networks":
                self.zones[ZONE]["networkIds"] = []

        def list_all(self, path):
            result = super().list_all(path)
            if path == "firewall/zones" and "agent" in self.networks:
                self.zones[ZONE]["networkIds"] = ["agent"]
            return result

    site = DelayedMembership()
    firewall.apply(site, POLICY)
    assert not firewall.plan(site, POLICY)


def test_acknowledged_but_missing_zone_blocks_followup_writes():
    class LostZone(Controller):
        def write(self, method, path, body):
            if path != "firewall/zones":
                raise AssertionError("attempted a write without an agent zone")

    with pytest.raises(UnifiError, match="readback"):
        firewall.apply(LostZone(), POLICY)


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
