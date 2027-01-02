{
  lib,
  python3,
  pythonRuffCheckHook,
}:
python3.pkgs.buildPythonApplication {
  pname = "unifi-sync";
  version = "0.1.0";
  pyproject = true;

  src = ./.;

  build-system = [ python3.pkgs.setuptools ];
  dependencies = [
    python3.pkgs.prometheus-client
    python3.pkgs.pydantic
  ];

  nativeCheckInputs = with python3.pkgs; [
    mypy
    pythonRuffCheckHook
    pytestCheckHook
    pytest-cov
  ];

  preCheck = ''
    mypy src/unifi_sync
  '';

  pythonImportsCheck = [ "unifi_sync" ];

  meta = {
    description = "Sync declarative UniFi reservations, DHCP settings, DNS records, and static routes";
    license = lib.licenses.mit;
    mainProgram = "unifi-sync";
    platforms = lib.platforms.linux;
  };
}
