# Operator SSH credentials

Operators sign local Git commits and tags with the first available credential
in `host.git.signing.keys`. With an empty list, or in a forwarded SSH session,
Git uses the existing hardware identities from `sshKeys.hardware`.

Local sessions use the configured agent: stock OpenSSH for file credentials,
`openssh-yubikey` for YubiKeys, and Secretive for Secure Enclave credentials.
SSH sessions preserve the forwarded agent, so approval happens on the originating
machine.

The work Mac installs Secretive for enrollment. To enable its dedicated
signers, record the public key for `~/.ssh/id_ed25519_sk_work_main_signing`
as `work.main.signingPublicKey` in the YubiKey inventory and the Secure Enclave
public key as `keys.workLaptopSecretive` in the SSH inventory.
The work Mac prefers the keyboard YubiKey, then Secretive. A discovery error
or canceled signature stops the operation.

For SSH authentication and the default Git signing policy, the agent loads
the first connected YubiKey in the SSH preference order. It removes other
configured authentication handles and preserves unrelated identities.
Open a fresh shell after changing agent configuration.

SSH tickets are scoped to their destination and stay out of the agent.
Onward SSH and forwarded-agent sudo use the operator's hardware identity.

Device names, serials, and public keys belong in the
[YubiKey inventory](../../../inventory/yubikeys.nix) and
[SSH inventory](../../../inventory/ssh/default.nix).
Configure handle paths with `host.ssh.credentials.yubikey.identityFiles`.
Keep the corresponding `.pub` files beside the handles. The OpenSSH
[patches](../../../patches) use the [device resolver](../../../pkgs/ssh-device).
On YubiKey hosts, the resolver reads device mappings and PIN-prompt policy
from `/etc/ssh/ssh-device-identities.json` for each request.

A per-user service keeps YubiKey discovery warm at login. Launchd manages it
on macOS and systemd manages it on Linux.
OpenSSH asks it directly whether to prompt for a PIN and looks up the device
again after PIN entry, so unplugging a key takes effect before signing.
If the service is unavailable, the lookup fails and OpenSSH stops signing.
Identity loading and PIN entry stay with the client.

PIN and touch prompts identify known keys by inventory name. macOS uses native
dialogs and a SketchyBar indicator; Linux graphical sessions use Zenity.
Touch only the intended flashing token. The SSH FIDO2 PIN is separate from
the PIV PIN used for SOPS.

Frame's pre-boot SSH accepts the mair Secretive key and shared home YubiKey.
Login starts the restricted unlock command; the disk passphrase is still needed.

Builds use separate root-only software keys and an untrusted `nix-ssh` account.
See [builder access](../../../common/_mixins/builders/README.md).
