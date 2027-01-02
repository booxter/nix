{ pkgs, ... }:
let
  inherit (pkgs) lib;
  site =
    (lib.evalModules {
      modules = [
        ../../common/_mixins/site/options.nix
        ../../common/_mixins/site/home.nix
      ];
    }).config.host.site;
  policy = import ../../common/_lib/agent-policy.nix { inherit site; };
  inherit (policy) monitor workstation gateway;
  devices = {
    Internal = "eth1";
    Agents = "eth2";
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
  admin = site.lan.reservations.frame.address;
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
  name = "workstation-network";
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
              iifname "eth2" oifname "eth3" ip saddr ${workstation} accept
            }
          '';
        };
      };
    };
    operator = host 1 admin 16 lanGateway // {
      systemd.services = listeners [ 443 ];
    };
    fana = host 1 monitor 16 lanGateway // {
      systemd.services = listeners (
        policy.ingestionPorts
        ++ [
          443
          11443
        ]
      );
    };
    internet = host 3 public 24 "11.0.0.1" // {
      systemd.services = listeners [ 443 ];
    };
    agent = lib.recursiveUpdate (host 2 workstation 24 gateway) {
      services.openssh.enable = true;
      systemd.services = listeners policy.scrapePorts;
      networking.firewall = {
        enable = true;
        allowedTCPPorts = policy.scrapePorts;
      };
    };
  };
  testScript = ''
    start_all()
    for machine in machines:
        machine.wait_for_unit("multi-user.target")

    def connect(address, port):
        return f"nc -zw2 {address} {port}"

    def verify():
        operator.succeed("ssh-keyscan -T 4 -t ed25519 ${workstation} | grep ssh-ed25519")
        agent.succeed(connect("${gateway}", 53), connect("${public}", 443))
        for port in ${builtins.toJSON policy.ingestionPorts}:
            agent.succeed(connect("${monitor}", port))
        agent.fail(connect("${monitor}", 11443))
        for port in ${builtins.toJSON policy.scrapePorts}:
            fana.succeed(connect("${workstation}", port))
            operator.fail(connect("${workstation}", port))
        for target in ["${monitor}", "${admin}", "${gateway}", "11.0.0.3"]:
            agent.fail(connect(target, 443))
        internet.fail(connect("${workstation}", 22))
        agent.fail(connect("fd00:1::2", 443))

    router.succeed("ip -6 addr add fd00:1::1/64 dev eth1 nodad", "ip -6 addr add fd00:2::1/64 dev eth2 nodad")
    operator.succeed("ip -6 addr add fd00:1::2/64 dev eth1 nodad", "ip -6 route add fd00:2::/64 via fd00:1::1")
    agent.succeed("ip -6 addr add fd00:2::2/64 dev eth1 nodad", "ip -6 route add fd00:1::/64 via fd00:2::1")
    router.succeed(connect("fd00:1::2", 443), connect("${admin}", 443), connect("${monitor}", 443))
    operator.succeed(connect("${lanGateway}", 443))
    verify()
    agent.succeed("systemctl stop firewall")
    verify()
  '';
}
