{ lib, pkgs }:
let
  evaluate =
    changes:
    (lib.evalModules {
      modules = [
        ../../common/_mixins/site
        {
          options = {
            assertions = lib.mkOption { type = lib.types.listOf lib.types.attrs; };
            host.wireguard.networks = lib.mkOption {
              default = (import ../../inventory/wireguard.nix).servers;
            };
          };
        }
        { host.site.networks = changes; }
      ];
    }).config;
  extra = {
    vlan = 85;
    cidr = "10.85.0.0/24";
    gateway.address = "10.85.0.1";
    dhcp.range = {
      start = "10.85.0.100";
      end = "10.85.0.200";
    };
  };
  invalid =
    changes: lib.any (check: !check.assertion) (evaluate { test = extra // changes; }).assertions;
  duplicate = {
    address = "10.85.0.10";
    macAddress = "bc:24:11:85:00:10";
  };
in
assert invalid { vlan = (evaluate { }).host.site.networks.agents.vlan; };
assert invalid { cidr = "10.0.0.0/8"; };
assert invalid {
  reservations.outside = duplicate // {
    address = "10.86.0.10";
  };
};
assert invalid {
  reservations = {
    one = duplicate;
    two = duplicate // {
      macAddress = "bc:24:11:85:00:11";
    };
  };
};
pkgs.runCommand "site-networks" { } "touch $out"
