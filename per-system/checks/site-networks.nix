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
            host.network.lanDomain = lib.mkOption { default = "home.arpa"; };
          };
        }
        { host.site.networks = changes; }
      ];
    }).config;
  config = evaluate { };
  site = import ../../common/_lib/site-network.nix { inherit config; };
  staged = import ../../common/_lib/site-network.nix {
    inherit config;
    pending = [ "zoltar" ];
  };
  valid = cfg: lib.all (check: check.assertion) cfg.assertions;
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
    changes:
    !valid (evaluate {
      test = extra // changes;
    });
  duplicate = {
    address = "10.85.0.10";
    macAddress = "bc:24:11:85:00:10";
  };
in
assert valid config;
assert valid (evaluate {
  test = extra;
});
assert invalid { vlan = 84; };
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
assert site.addressFor "fana" == "192.168.13.110";
assert !(staged.reservations ? zoltar);
assert lib.all (record: record.domain != "zoltar.home.arpa") staged.taggedDnsRecords;
assert site.reservations.zoltar.macAddress == "bc:24:11:84:00:10";
assert lib.any (
  record: record.domain == "zoltar.home.arpa" && record.ipv4Address == site.addressFor "zoltar"
) site.taggedDnsRecords;
pkgs.runCommand "site-networks" { } "touch $out"
