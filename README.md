# Nix configs

This repo provides flake apps and scripts as the primary interfaces. The
`Makefile` is a convenience wrapper for a few host build commands.

Inputs are pinned with [Tack](https://github.com/manic-systems/tack) in
`.tack/pins.toml`. Use `nix run .#tack -- update` to update them, or pass an input
name to update a single pin. Developer environments also provide `tack` directly.
GitHub inputs use the `gh:` shorturl. Shared dependencies follow the rules in
`[all_follow]`; Proxmox keeps its own tested nixpkgs pins.

## Build and Deploy

```sh
# Host builds
make nixos WHAT=frame
make darwin WHAT=mair

# Local VMs
nix run .#vm -- --help
nix run .#vm -- builder1
nix run .#vm -- --gui frame
nix run .#vm -- srvarr
nix run .#vm -- fana
nix run .#vm -- gw
nix run .#vm -- org
nix run .#vm -- beast
nix run .#vm -- --gui mair

# Config diff between two Git revisions
nix run .#diff -- frame <old-rev> <new-rev>
nix run .#diff -- mair <old-rev> <new-rev>

# Proxmox VM deploy
nix run .#prox-deploy -- srvarr prx1-lab
nix run .#prox-deploy -- fana prx1-lab
nix run .#prox-deploy -- gw prx1-lab
nix run .#prox-deploy -- org prx1-lab

# Disk helpers
nix run .#deploy -- --disko frame /dev/sdX
```

Local VM and disk provisioning commands resolve the enclosing Git checkout at
runtime and must be run from inside one.

Darwin VMs use [nix-darwin-vm](https://github.com/booxter/nix-darwin-vm)
and require an Apple silicon Mac with macOS 27 or newer. They run headless by
default; `--gui` opens a display. The first run downloads a macOS restore image
and installs Nix. Later runs reuse the disk and activate the current configuration.
The wrapper opens an interactive guest shell after activation, so run it from a
terminal. This also works with `--gui`. After logout, press Enter to reconnect,
or Ctrl-C or Ctrl-D at the reconnect prompt to stop the VM.
Guest settings belong under `virtualisation.vmVariant` in the host configuration.
The guest inherits the host's services and secret requirements. Socket forwarding
uses the hypervisor's `~/.ssh/sops/local.sock` service for SOPS
decryption, with hardware approval on the hypervisor. Operator private keys stay
on the hypervisor; decrypted secrets are installed in the guest. Keep the runner
connected for later decryption, and restart it after a guest reboot.

New Darwin VM disks are 100 GiB, rounded up to 108 decimal GB by Tart. Disk size
changes only apply when creating a VM. For an existing guest that needs a larger
disk, set a fresh `virtualisation.vmVariant.virtualisation.stateDirectory`.

For an additional connection from another terminal:

```sh
nix run .#darwinConfigurations.mair.config.system.build.vmSsh

# Forward the caller's SSH agent into the guest.
nix run .#darwinConfigurations.mair.config.system.build.vmSsh -- --forward-agent
```

Run both commands from the same directory. VM disks and credentials are stored in
`./<hostname>-vm` and preserved when the VM stops.

## Fleet updates

Update multiple machines over SSH with `nix run .#deploy` (defaults to
`--all`):

```sh
# Update all personal machines (default)
nix run .#deploy -- -A

# Stage a NixOS config for reboot instead of switching immediately
nix run .#deploy -- --branch ci/flake-update --boot srvarr

# Update all work machines
nix run .#deploy -- -A --work

# Update a subset interactively
nix run .#deploy -- -A --select

# Dry run (print selected hosts only)
nix run .#deploy -- -A --dry-run
```

Deployments to different hosts can run at the same time. If a selected host is
already being deployed from this machine, wait for that deployment to finish and
retry.

Remote deployments copy the committed source to the target, where Nix builds the
deployment helper and system using the target's configured caches and builders.
The controller does not build or publish the remote system closure. Signature
checks remain enabled when copying the content-addressed source.

## Secrets

See [SOPS tools](apps/sops/README.md) for secret management commands and
Touch ID/YubiKey authentication over SSH.

## Tests

Run Bats checks:

```sh
system="$(nix eval --impure --raw --expr builtins.currentSystem)"
nix build ".#checks.${system}.bats" --no-link
```

Run full flake checks (same entrypoint used in CI):

```sh
nix flake check -L --show-trace
```

## CI

CI matrix selection rules and skip behavior are documented in
[.github/README.md](.github/README.md).

## Machines

All VMs run on Proxmox hosts. Use `prox-deploy` (a wrapper around `nixmoxer`)
for installation and `deploy` for subsequent updates.

Before installing a guest, store its unencrypted Ed25519 SSH host private key
in `pass` at `host/<guest>/ssh_host_ed25519_key`. Its public key must match
`nixos/<guest>/ssh_host_ed25519_key.pub`; prepare the host's SOPS recipients,
passwords, and builder credentials before installation. Keep the private key
outside the checkout and store only the key itself in the password-store entry.

`prox-deploy` validates that identity before creating a VM. It then delivers
the key over SSH to the Proxmox node and through the guest agent to the installer.
The installer waits for the validated identity before formatting, places it in
the installed system using disko's post-mount hook, and continues the existing
offline installation. The command waits for the installed host's SSH access and
SOPS decryption to succeed. On nodes that require a sudo password, deploy the
updated node configuration first: it grants the operator passwordless sudo for
the two required guest-agent commands. Access is checked before VM creation.
Normal SSH host-key verification applies to both the node and the guest.

### Infra (DHCP, Proxmox)

| Machine | Type | Purpose | Config | Includes |
| --- | --- | --- | --- | --- |
| `beast` | NixOS (x86_64-linux) | NAS storage + Jellyfin server. | [nixos/beast/default.nix](nixos/beast/default.nix) | [common](common), [nixos](nixos) |
| `nvws` | Proxmox host | Work Proxmox node configuration. Single node. Also serves as a remote x86_64-linux builder for work machines. | [nixos/nvws/default.nix](nixos/nvws/default.nix) | [common](common), [nixos](nixos) |
| `prx1-lab` | Proxmox host | Lab Proxmox node (cluster leader) and TFTP/netboot host. | [nixos/prx1-lab/default.nix](nixos/prx1-lab/default.nix) | [common](common), [nixos](nixos) |
| `prx2-lab` | Proxmox host | Lab Proxmox node (cluster member). | [nixos/prx2-lab/default.nix](nixos/prx2-lab/default.nix) | [common](common), [nixos](nixos) |
| `prx3-lab` | Proxmox host | Lab Proxmox node (cluster member). | [nixos/prx3-lab/default.nix](nixos/prx3-lab/default.nix) | [common](common), [nixos](nixos) |

### Nix infra

| Machine | Type | Purpose | Config | Includes |
| --- | --- | --- | --- | --- |
| `builder1` | CI VM | Primary builder VM for CI and heavy Nix builds. | [nixos/default.nix](nixos/default.nix) | [common](common), [nixos](nixos) |
| `builder2` | CI VM | Additional builder VM (same profile as `builder1`). | [nixos/default.nix](nixos/default.nix) | [common](common), [nixos](nixos) |
| `builder3` | CI VM | Additional builder VM (same profile as `builder1`). | [nixos/default.nix](nixos/default.nix) | [common](common), [nixos](nixos) |
| `ci` | CI VM | GitHub Actions coordinator using the fleet's remote builders. | [nixos/ci/default.nix](nixos/ci/default.nix) | [common](common), [nixos](nixos) |

### Clients (macs, frame)

| Machine | Type | Purpose | Config | Includes |
| --- | --- | --- | --- | --- |
| `mair` | macOS (aarch64-darwin) | Personal Mac workstation. | [darwin/mair/default.nix](darwin/mair/default.nix) | [common](common), [darwin](darwin) |
| `mmini` | macOS (aarch64-darwin) | Mac mini workstation. | [darwin/default.nix](darwin/default.nix) | [common](common), [darwin](darwin) |
| `JGWXHWDL4X` | macOS (aarch64-darwin) | Work Mac. | [darwin/default.nix](darwin/default.nix) | [common](common), [darwin](darwin) |
| `frame` | NixOS (x86_64-linux) | Desktop workstation. | [nixos/frame/default.nix](nixos/frame/default.nix) | [common](common), [nixos](nixos) |

### Media servers

[`beast`](nixos/beast/jellyfin/README.md) runs Jellyfin and its configuration service.

| Machine | Type | Purpose | Config | Includes |
| --- | --- | --- | --- | --- |
| `srvarr` | NixOS VM | Media automation stack (Arr suite). | [nixos/srvarr/default.nix](nixos/srvarr/default.nix) | [common](common), [nixos](nixos) |

### Infra services

| Machine | Type | Purpose | Config | Includes |
| --- | --- | --- | --- | --- |
| `fana` | NixOS VM | Local Grafana stack (Grafana + Prometheus + Loki + Alloy log shipping). | [nixos/fana/default.nix](nixos/fana/default.nix) | [common](common), [nixos](nixos) |
| `pki` | NixOS VM | Home fleet control-plane VM for internal PKI, PKI rotation, and UniFi state sync. | [nixos/pki/default.nix](nixos/pki/default.nix) | [common](common), [nixos](nixos) |
| `gw` | Network VM | Minimal WireGuard gateway VM for remote LAN access. | [nixos/gw/default.nix](nixos/gw/default.nix) | [common](common), [nixos](nixos) |
| `org` | NixOS VM | Org software VM. Starter service: Vikunja with Prometheus metrics scraped by `fana`. | [nixos/org/default.nix](nixos/org/default.nix) | [common](common), [nixos](nixos) |
