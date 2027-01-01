{ lib, pkgs }:
let
  command = import ../../nixos/_mixins/observability/grafana/mcp/command.nix {
    inherit lib pkgs;
    address = "127.0.0.1:18765";
    allowedHost = "127.0.0.1:18765";
    logHosts = [
      "beast"
      "fana"
    ];
  };
in
pkgs.runCommand "grafana-mcp-read-only" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  python ${./grafana-mcp/test.py} ${lib.escapeShellArgs command}
  touch "$out"
''
