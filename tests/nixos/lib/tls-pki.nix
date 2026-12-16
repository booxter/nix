{
  clientName ? null,
  pkgs,
  serverName,
}:
let
  python = pkgs.python3.withPackages (ps: [ ps.cryptography ]);
in
pkgs.runCommand "nixos-test-tls-pki"
  {
    SERVER_NAME = serverName;
    CLIENT_NAME = clientName;
  }
  ''
    mkdir "$out"
    cd "$out"
    ${python}/bin/python ${./tls-pki.py}
  ''
