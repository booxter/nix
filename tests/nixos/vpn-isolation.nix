{ inputs, pkgs }:
let
  fixtures = ./vpn-isolation;
  # Public test keys, also used by nixpkgs' WireGuard tests.
  clientKey = "OPuVRS2T0/AtHDp3PXkNuLQYDiqJaBEEnYe42BSnJnQ=";
  clientPublicKey = "IujkG119YPr2cVQzJkSLYCdjpHIDjvr/qH1w1tdKswY=";
  peerKey = "uO8JVo/sanx2DOM0L9GUEtzKZ82RGkRnYgpaYc7iXmg=";
  peerPublicKey = "Ks9yRJIi/0vYgRmn14mIOQRwkcUGBujYINbMpik2SBI=";
  webRoot = pkgs.writeTextDir "index.html" "confined\n";
  httpServices = builtins.listToAttrs (
    map
      (port: {
        name = "http-${toString port}";
        value = {
          wantedBy = [ "multi-user.target" ];
          serviceConfig.ExecStart = "${pkgs.python3}/bin/python -m http.server ${toString port} --bind 0.0.0.0 --directory ${webRoot}";
        };
      })
      [
        8080
        8081
        8082
        8083
      ]
  );
  udpServices = builtins.listToAttrs (
    map
      (port: {
        name = "udp-${toString port}";
        value = {
          wantedBy = [ "multi-user.target" ];
          serviceConfig.ExecStart = "${pkgs.socat}/bin/socat UDP4-RECVFROM:${toString port},fork EXEC:${pkgs.coreutils}/bin/cat";
        };
      })
      [
        8082
        8083
      ]
  );
in
pkgs.testers.runNixOSTest {
  name = "vpn-isolation";
  node.specialArgs = { inherit inputs; };

  defaults = {
    networking.useDHCP = false;
    environment.systemPackages = [
      pkgs.bind.dnsutils
      pkgs.curl
      pkgs.socat
    ];
  };

  nodes = {
    client = {
      imports = [ ../../nixos/_mixins/vpn ];

      networking = {
        nameservers = [ "192.168.1.2" ];
        interfaces.eth1 = {
          ipv4 = {
            addresses = [
              {
                address = "192.168.1.1";
                prefixLength = 24;
              }
            ];
            routes = [
              {
                address = "10.100.0.0";
                prefixLength = 16;
                via = "192.168.1.2";
              }
            ];
          };
          ipv6 = {
            addresses = [
              {
                address = "fd00:1::1";
                prefixLength = 64;
              }
            ];
            routes = [
              {
                address = "fd00:100::";
                prefixLength = 64;
                via = "fd00:1::2";
              }
              {
                address = "fd00:101::";
                prefixLength = 64;
                via = "fd00:1::2";
              }
            ];
          };
        };
      };

      host.vpn = {
        namespaces.wg = {
          bridgeAddress = "192.168.15.5";
          namespaceAddress = "192.168.15.1";
          wireguardConfigFile = "/etc/wireguard.conf";
          # Include DNS in the bridge routes to exercise DNS policy routing
          # and its fallback guard. These routes must not allow new LAN egress.
          allowedIngress = [
            "192.168.1.0/24"
            "fd00:1::/64"
            "10.100.0.1/32"
            "fd00:100::1/128"
          ];
        };
        clients = builtins.mapAttrs (_: _: { namespace = "wg"; }) (httpServices // udpServices) // {
          http-8080 = {
            namespace = "wg";
            bridgeTcpPorts = [ 8080 ];
          };
          http-8082 = {
            namespace = "wg";
            forwardedPorts.tcp = {
              port = 8082;
              protocol = "tcp";
            };
          };
          udp-8083 = {
            namespace = "wg";
            forwardedPorts.udp = {
              port = 8083;
              protocol = "udp";
            };
          };
          probe.namespace = "wg";
        };
      };

      environment.etc."wireguard.conf".text = ''
        [Interface]
        PrivateKey = ${clientKey}
        Address = 10.100.0.2/24, fd00:100::2/64
        DNS = 10.100.0.1, fd00:100::1

        [Peer]
        PublicKey = ${peerPublicKey}
        AllowedIPs = 0.0.0.0/0, ::/0
        Endpoint = 192.168.1.2:51820
      '';

      systemd.tmpfiles.rules = [ "d /run/vpn-test 0700 root root -" ];
      systemd.services =
        httpServices
        // udpServices
        // {
          probe = {
            path = [
              pkgs.bind.dnsutils
              pkgs.curl
              pkgs.getent
              pkgs.socat
            ];
            environment.RES_OPTIONS = "attempts:1 timeout:1";
            unitConfig.StartLimitIntervalSec = 0;
            serviceConfig = {
              Type = "oneshot";
              ExecStart = "${pkgs.python3}/bin/python ${fixtures + "/probe.py"}";
            };
          };
        };
    };

    peer = {
      networking = {
        # Plain HTTP/DNS are intentional: this isolated VM network acts as
        # both the VPN provider and the reachable, untrusted LAN.
        firewall.enable = false;
        interfaces = {
          eth1 = {
            ipv4.addresses = [
              {
                address = "192.168.1.2";
                prefixLength = 24;
              }
            ];
            ipv4.routes = [
              {
                address = "192.168.15.0";
                prefixLength = 24;
                via = "192.168.1.1";
              }
            ];
            ipv6.addresses = [
              {
                address = "fd00:1::2";
                prefixLength = 64;
              }
            ];
          };
          lo = {
            ipv4.addresses = [
              {
                address = "10.100.1.1";
                prefixLength = 32;
              }
            ];
            ipv6.addresses = [
              {
                address = "fd00:101::1";
                prefixLength = 128;
              }
            ];
          };
        };
        wireguard.interfaces.wg0 = {
          ips = [
            "10.100.0.1/24"
            "fd00:100::1/64"
          ];
          listenPort = 51820;
          privateKey = peerKey;
          peers = [
            {
              publicKey = clientPublicKey;
              allowedIPs = [
                "10.100.0.2/32"
                "fd00:100::2/128"
              ];
            }
          ];
        };
      };

      services = {
        nginx = {
          enable = true;
          virtualHosts.default = {
            default = true;
            locations."/".extraConfig = "return 200 '$remote_addr';";
          };
        };
        dnsmasq = {
          enable = true;
          settings = {
            no-resolv = true;
            local = "/test/";
            address = "/test/10.100.1.1";
          };
        };
      };

      systemd.services.leak-monitor.serviceConfig.ExecStart =
        "${pkgs.tcpdump}/bin/tcpdump --immediate-mode -U -n -i eth1 -w /run/leaks.pcap port 53 or port 80";
      environment.systemPackages = [ pkgs.tcpdump ];
    };
  };

  testScript = builtins.readFile (fixtures + "/test.py");
}
