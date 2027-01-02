{ inputs, pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "proxmox-access";
  # The bridge family hooks and VLAN devices need a real guest kernel.
  nodes.node = {
    imports = [
      (inputs.proxmox-nixos + "/modules/proxmox-ve/bridges.nix")
      ../../nixos/_mixins/proxmox/access-bridge.nix
    ];
    host.proxmox.accessVlan = 84;
    networking.useNetworkd = true;
    systemd.network = {
      netdevs."10-lan-bridge".netdevConfig = {
        Name = "vmbr0";
        Kind = "bridge";
        MACAddress = "02:00:00:00:00:01";
      };
      networks."10-lan" = {
        matchConfig.Name = "uplink";
        networkConfig.Bridge = "vmbr0";
      };
      networks."10-lan-bridge" = {
        matchConfig.Name = "vmbr0";
        address = [ "192.168.0.2/24" ];
      };
    };
  };
  testScript = ''
    node.start()
    node.wait_for_unit("proxmox-access")

    def attach(name, device, address, bridge=None):
        node.succeed(
            f"ip netns add {name}",
            f"ip link add {device} type veth peer name nic netns {name}",
            f"ip -n {name} addr add {address}/24 dev nic",
            f"ip -n {name} link set nic up",
            f"ip link set {device} up",
        )
        if bridge:
            node.succeed(f"ip link set {device} master {bridge}")

    def tagged(name, address):
        node.succeed(
            f"ip -n {name} link add link nic name tagged type vlan id 84",
            f"ip -n {name} addr add {address}/24 dev tagged",
            f"ip -n {name} link set tagged up",
        )

    def ping(name, address):
        return f"ip netns exec {name} ping -c1 -W1 {address}"

    attach("gateway", "uplink", "192.168.0.1")
    tagged("gateway", "10.84.0.1")
    node.wait_until_succeeds("ip link show vlan84 | grep 'master vmbr84'", timeout=30)
    attach("native", "tap1", "192.168.0.3", "vmbr0")
    attach("agent", "tap2", "10.84.0.10", "vmbr84")
    attach("peer", "tap3", "10.84.0.11", "vmbr84")
    node.wait_until_succeeds(ping("gateway", "192.168.0.2"), timeout=20)
    node.succeed("grep -x 02:00:00:00:00:01 /sys/class/net/vmbr0/address")
    node.succeed(ping("native", "192.168.0.1"), ping("agent", "10.84.0.1"), ping("peer", "10.84.0.1"))
    node.fail(ping("agent", "10.84.0.11"))
    node.succeed("ip -n agent addr add 192.168.0.4/24 dev nic")
    node.fail(ping("agent", "192.168.0.1"), ping("agent", "192.168.0.2"))
    tagged("native", "10.84.0.12")
    node.fail(ping("native", "10.84.0.1"))
    node.succeed(ping("native", "192.168.0.1"), ping("agent", "10.84.0.1"))
  '';
}
