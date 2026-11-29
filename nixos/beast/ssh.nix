{ config, lib, ... }:
let
  recoveryServices = [
    "sshd"
    "dhcpcd"
    "resolvconf"
    "network-local-commands"
  ]
  ++ map (interface: "network-addresses-${interface}") (
    builtins.attrNames config.networking.interfaces
  )
  ++ lib.optional config.services.openssh.generateHostKeys "sshd-keygen";
in
{
  # sysinit.target waits for local filesystems and conflicts with emergency
  # mode. Recovery access must work without pulling that target back in.
  systemd.services = lib.mkMerge [
    (lib.genAttrs recoveryServices (_: {
      unitConfig = {
        DefaultDependencies = false;
        IgnoreOnIsolate = true;
      };
      before = [ "shutdown.target" ];
      conflicts = [ "shutdown.target" ];
    }))
    {
      sshd = lib.mkIf config.networking.firewall.enable {
        wants = [ "firewall.service" ];
        after = [ "firewall.service" ];
      };
      firewall = lib.mkIf config.networking.firewall.enable {
        unitConfig.IgnoreOnIsolate = true;
      };
    }
  ];

  systemd.targets.emergency.wants = [
    "sshd.service"
    "dhcpcd.service"
  ];
}
