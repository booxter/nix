{
  imports = [
    ./ci-runner.nix
    ./codex-remote.nix
    ./grafana-mcp.nix
    ./operator.nix
    ./users.nix
    ./vm-runner.nix
  ];

  system.stateVersion = 5;

  host.nix.builderClient = { };
  host.network.interfaces.en0 = { };

  host.remote-control.client = {
    vnc = { };
    x11 = { };
  };
}
