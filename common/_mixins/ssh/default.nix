{
  config,
  lib,
  sshKeys,
  ...
}:
let
  identityFor = key: {
    inherit (key) serial;
    public_key = key.publicKey;
    # Biometric models may need a touch before they need a PIN.
    pin_first = builtins.elem key.model [
      "YubiKey 5C Nano"
      "YubiKey 5C NFC"
    ];
  };
in
{
  imports = [
    ./access.nix
    ./git-signing.nix
    ./known-hosts.nix
    ./pre-boot.nix
    ./ticket-server.nix
    ./tickets.nix
  ];

  environment.etc = lib.mkIf (config.host.ssh.credentials.backend == "yubikey") {
    "ssh/ssh-device-identities.json".text = builtins.toJSON (map identityFor sshKeys.yubikeyIdentities);
  };

  # Keep quiet sessions alive during long builds, including those run by the Nix daemon.
  programs.ssh.extraConfig = lib.mkAfter ''
    Host *
      ServerAliveInterval 60
      ServerAliveCountMax 5
  '';

  services.openssh.enable = true;
  services.openssh.extraConfig = ''
    AcceptEnv SOPS_KEYSERVICE SOPS_ENABLE_LOCAL_KEYSERVICE
  '';
}
