{ pkgs, ... }:
let
  inherit (pkgs) lib;
  system = pkgs.stdenv.hostPlatform.system;
  ca = ./backup/client-key;
  hosts = import ../../inventory/hosts.nix {
    inherit lib;
    fleetHosts = {
      nixos = {
        zoltar = ./.;
        issuer = ./.;
      };
      darwin = { };
    };
    ssh.ticketIssuers.issuer = lib.removeSuffix "\n" (builtins.readFile ./backup/client-key.pub);
  };
  inner = pkgs.testers.runNixOSTest {
    name = "local-build";
    containers.guest = { };
    testScript = ''
      guest.start()
      guest.wait_for_unit("multi-user.target")
      guest.succeed("test -c /dev/null")
    '';
  };
  # Instantiate inside the VM so the guest's Nix daemon runs the container.
  build = pkgs.writeText "local-test.nix" ''
    let
      bash = builtins.storePath "${pkgs.bash}";
      coreutils = builtins.storePath "${pkgs.coreutils}";
      driver = builtins.storePath "${inner.driver}";
    in builtins.derivation {
      name = "local-test";
      system = "${system}";
      requiredSystemFeatures = [ "uid-range" "devnet" ];
      builder = "''${bash}/bin/bash";
      PATH = "''${coreutils}/bin";
      args = [ "-ec" "mkdir $out; ''${driver}/bin/nixos-test-driver -o $out" ];
    }
  '';
in
pkgs.testers.runNixOSTest {
  name = "zoltar-access";
  node.specialArgs = {
    inherit system;
    fleetInventory = { inherit hosts; };
    sshKeys.sudo.home = [ ];
  };
  # The outer VM needs its own Nix daemon, sandbox and activation script.
  nodes.zoltar = { config, ... }: {
    imports = [
      ../../common/_mixins/security/sudo.nix
      ../../nixos/_mixins/security/sudo.nix
      ../../common/_mixins/ssh/tickets.nix
      ../../common/_mixins/ssh/ticket-server.nix
      ../../nixos/zoltar/identities.nix
      ../../nixos/zoltar/builds.nix
    ];
    options.host = {
      trusted = lib.mkOption { type = lib.types.bool; };
      username = lib.mkOption { default = "operator"; };
      realm = lib.mkOption { default = "home"; };
    };
    config = {
      host.trusted = false;
      _module.args.hostTrust = {
        zoltar = config.host.trusted;
        issuer = true;
      };
      virtualisation.memorySize = 4096;
      virtualisation.additionalPaths = [ build ];
      system.switch.enable = true;
      services.openssh.enable = true;
      users.users.operator = {
        isNormalUser = true;
        extraGroups = [ "wheel" ];
        initialPassword = "test-password";
      };
      users.users.zoltar.openssh.authorizedKeys.keyFiles = [ ./backup/server-key.pub ];
      environment.etc."targets.json".text = builtins.toJSON (
        map (target: target // { principal = "operator@${target.name}"; }) config.host.ssh.tickets.targets
      );
      nix.package = pkgs.nix;
      nix.settings = {
        sandbox = lib.mkForce true;
        substituters = lib.mkForce [ ];
        min-free = lib.mkForce 0;
        max-free = lib.mkForce 0;
        trusted-users = [
          "root"
          "operator"
        ];
      };
    };
  };
  testScript = ''
    import shlex

    zoltar.start()
    zoltar.wait_for_unit("multi-user.target")
    zoltar.wait_for_open_port(22)
    zoltar.succeed("install -m600 ${ca} /root/ca", "install -m600 ${./backup/server-key} /root/key")
    zoltar.succeed("ssh-agent -a /root/agent")
    ensure = (
        "${pkgs.ssh-ticket}/bin/ssh-ticket ensure --targets-file /etc/targets.json "
        "--state-dir /root/state --key /root/ticket --ca-key /root/ca --no-ca-agent --quiet zoltar"
    )
    zoltar.succeed(ensure, ensure)
    ssh = "SSH_AUTH_SOCK=/root/agent ssh -An -o BatchMode=yes -o StrictHostKeyChecking=no "
    operator = ssh + "-i /root/ticket -o CertificateFile=/root/state/zoltar-cert.pub operator@localhost "
    zoltar.succeed(operator + shlex.quote('test -z "$SSH_AUTH_SOCK" && echo test-password | sudo -S true'))
    zoltar.succeed(operator + "sudo -n /run/current-system/bin/switch-to-configuration dry-activate")
    zoltar.fail(ssh + "-i /root/key zoltar@localhost true")

    agent = "cd /tmp && sudo -Hu zoltar "
    zoltar.succeed(agent + "test -w /home/zoltar")
    zoltar.fail(agent + "sudo -n true")
    denial = zoltar.fail(agent + "nix-store --verify --repair 2>&1")
    assert "privileged" in denial or "trusted" in denial, denial
    zoltar.succeed("install -m600 -o zoltar-tunnel /dev/null /run/tunnel-key")
    for path in ["/home/operator", "/root/ca", "/run/tunnel-key", "/etc/ssh/ssh_host_ed25519_key"]:
        zoltar.fail(agent + "test -r " + path)

    zoltar.succeed(agent + "nix-build --no-out-link ${build}")
  '';
}
