{ config, pkgs, ... }:
let
  operator = config.host.username;
in
{
  services.openssh.settings.AllowUsers = [ operator ];
  users.groups = {
    zoltar = { };
    workstation-tunnel = { };
  };
  users.users = {
    ${operator}.homeMode = "0700";
    zoltar = {
      isNormalUser = true;
      group = "zoltar";
      homeMode = "0700";
      hashedPassword = "!";
    };
    workstation-tunnel = {
      isSystemUser = true;
      # nftables validates the loopback ACL before the guest passwd file exists.
      uid = 316;
      group = "workstation-tunnel";
      shell = "${pkgs.shadow}/bin/nologin";
    };
  };
}
