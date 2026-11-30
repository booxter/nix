{
  config,
  lib,
  osConfig,
  fleetInventory,
  pkgs,
  sshKeys,
  ...
}:
let
  sshBackend = import ./backend.nix {
    inherit pkgs;
    backend = osConfig.host.ssh.credentials.backend;
  };
  enabled = config.host.hm.env.roles.developer;
  inherit (sshBackend) useSecretive useYubikey;
  secretiveSocket = "${config.home.homeDirectory}/Library/Containers/com.maxgoedjen.Secretive.SecretAgent/Data/socket.ssh";
  signingKeys = osConfig.host.git.signing.keys;
  localSigner =
    key:
    if key ? yubikey then
      let
        device = fleetInventory.yubikeys.${osConfig.host.realm}.${key.yubikey.device};
      in
      {
        kind = "yubikey";
        inherit (device) serial;
        public_key = device.signingPublicKey;
        handle = "${config.home.homeDirectory}/.ssh/${key.yubikey.identityFile}";
      }
    else
      {
        kind = "secretive";
        public_key = pkgs.writeText "secretive-signing.pub" key.secretive.publicKey;
        socket = secretiveSocket;
      };
  secretiveAuthSockInit = ''
    if [ -z "$SSH_AUTH_SOCK" -o -z "$SSH_CONNECTION" ]; then
      export SSH_AUTH_SOCK="${secretiveSocket}"
    fi
  '';
  yubikeyIdentityFiles = map (
    name: "${config.home.homeDirectory}/.ssh/${name}"
  ) osConfig.host.ssh.credentials.yubikey.identityFiles;
  yubikeyIdentityConfig = ''
    # Refresh local agent selection before SSH reads its identities.
    Match exec "test -z \"$SSH_CONNECTION\" && ${lib.getExe' yubikeyAgent "yubikey-agent"} >/dev/null"

    Match exec "test -z \"$SSH_CONNECTION\""
    ${lib.concatMapStrings (path: "  IdentityFile ${path}\n") yubikeyIdentityFiles}
      IdentitiesOnly yes

    Match exec "test -n \"$SSH_CONNECTION\" && test -S \"$SSH_AUTH_SOCK\""
      IdentitiesOnly no

    Host *
  '';
  signingKey = pkgs.callPackage ./pkgs/git-hardware-signing-key {
    openssh = sshBackend.openssh;
    approvedKeysFile = pkgs.writeText "hardware-signing-keys" (
      lib.concatMapStrings (key: key + "\n") sshKeys.hardware
    );
    localIdentityCommand = if useYubikey then lib.getExe' yubikeyAgent "yubikey-agent" else null;
    localSigners = map localSigner signingKeys;
  };
  yubikeyAgent = pkgs.callPackage ./pkgs/yubikey-agent.nix {
    identityFiles = yubikeyIdentityFiles;
  };
in
{
  config = lib.mkIf enabled (
    lib.mkMerge [
      {
        programs.ssh.settings."*".AddKeysToAgent = if useSecretive then "no" else "yes";
      }
      (lib.mkIf (useSecretive || useYubikey || signingKeys != [ ]) {
        programs.git.settings.gpg.ssh.defaultKeyCommand = lib.getExe signingKey;
      })
      (lib.mkIf (lib.any (key: key ? secretive) signingKeys) {
        programs.git.settings.gpg.ssh.program = toString (
          pkgs.writeShellScript "git-ssh-keygen" ''
            exec ${lib.getExe signingKey} --ssh-keygen "$@"
          ''
        );
      })
      (lib.mkIf useSecretive {
        home.file.".ssh/secretive.pub".text = osConfig.host.ssh.credentials.secretive.publicKey + "\n";
        programs.bash = {
          profileExtra = lib.mkOrder 900 secretiveAuthSockInit;
          initExtra = lib.mkOrder 900 secretiveAuthSockInit;
        };
        programs.zsh.envExtra = lib.mkOrder 900 secretiveAuthSockInit;
      })
      (lib.mkIf useYubikey {
        programs.ssh.extraConfig = lib.mkAfter yubikeyIdentityConfig;
      })
    ]
  );
}
