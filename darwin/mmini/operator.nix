{
  config,
  fleetInventory,
  sshKeys,
  ...
}:
{
  home-manager.users.${config.host.username}.host.hm.pass.yubikey = "main";

  host.ssh = {
    credentials.backend = "yubikey";
    operator.authorizedKeys = sshKeys.operators.mmini;
    tickets.issuer = {
      publicKey = sshKeys.ticketIssuers.mmini;
      keyName = "id_ed25519_sk_rk";
      useAgent = false;
    };
  };

  host.security.secrets.operator.ageIdentity = {
    backend = "yubikey";
    path = "${fleetInventory.yubikeys.home.main.ageIdentity}";
  };
}
