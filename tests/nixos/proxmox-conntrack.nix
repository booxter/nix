{ inputs, pkgs }:
let
  proxmox = inputs.proxmox-nixos;
  system = pkgs.stdenv.hostPlatform.system;
  nodePkgs = import proxmox.inputs.nixpkgs-stable {
    inherit system;
    overlays = [
      proxmox.overlays.${system}
      (import ../../nixos/_mixins/proxmox/packages.nix)
    ];
  };
  cluster = import (proxmox + "/tests/cluster-common.nix") { inherit (nodePkgs) lib; };
in
nodePkgs.testers.runNixOSTest {
  name = "proxmox-conntrack";
  nodes = cluster.nodes // {
    pve1 = {
      imports = [ cluster.nodes.pve1 ];
      # Accept agent requests and hold the connection open without answering.
      systemd.sockets.stalled-agent = {
        wantedBy = [ "sockets.target" ];
        socketConfig = {
          ListenStream = "/run/stalled-agent.sock";
          Accept = true;
        };
      };
      systemd.services."stalled-agent@" = {
        serviceConfig = {
          StandardInput = "socket";
          ExecStart = "${nodePkgs.coreutils}/bin/sleep infinity";
        };
      };
    };
  };
  extraBaseModules.imports = [ proxmox.nixosModules.proxmox-ve ];
  testScript = ''
    ${cluster.clusterSetupScript}
    ${cluster.vmSetupScript}
    ${cluster.conntrackSetupScript}

    migrate = "qm migrate ${toString cluster.vmid}"
    options = "--online --with-local-disks --targetstorage local"
    agent = "env SSH_AUTH_SOCK=/run/stalled-agent.sock"
    with subtest("the inherited agent accepts connections but never replies"):
        status, _ = pve1.execute(f"timeout 3 {agent} ssh-add -l")
        assert status == 124, status

    with subtest("local disk migration finishes with an unresponsive operator agent"):
        pve1.succeed(f"timeout --foreground 180 {agent} {migrate} pve2 {options} >&2")
        assert "lock:" not in pve2.succeed("qm config ${toString cluster.vmid}")

    ${cluster.clusterValidationScript}
    ${cluster.conntrackValidationScript}

    with subtest("explicit opt-out skips a new connection on the return trip"):
        flow = "-p udp -s 192.168.1.2 -d 192.168.1.1 --sport 12347 --dport 12348"
        marked = f"conntrack -L {flow} -m ${toString cluster.vmid} | grep -F 'mark=${toString cluster.vmid}'"
        pve2.succeed(f"conntrack -I {flow} -t 300 -m ${toString cluster.vmid}")
        pve2.succeed(marked)
        pve1.fail(marked)
        pve2.succeed(f"{migrate} pve1 {options} --with-conntrack-state 0")
        pve1.succeed("qm status ${toString cluster.vmid} | grep -F running")
        pve1.fail(marked)
  '';
}
