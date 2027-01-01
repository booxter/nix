{ lib, pkgs }:
let
  address = "127.0.0.1:18765";
  command = import ../../nixos/_mixins/observability/grafana/mcp/command.nix {
    inherit address lib pkgs;
    allowedHost = address;
    logHosts = [
      "beast"
      "fana"
    ];
  };
in
pkgs.runCommand "grafana-mcp-read-only"
  {
    nativeBuildInputs = with pkgs.python3Packages; [
      pytest
      pytest-httpserver
      requests
    ];
    MCP_COMMAND = builtins.toJSON command;
    MCP_URL = "http://${address}/mcp";
  }
  ''
    pytest -q -p no:cacheprovider ${./grafana-mcp}/test.py
    touch "$out"
  ''
