{
  lib,
  python3,
  pythonRuffCheckHook,
  stdenv,
  systemd,
  yubikey-manager,
  openssh,
}:
python3.pkgs.buildPythonApplication {
  pname = "ssh-device";
  version = "0.1.0";
  pyproject = true;
  src = ./.;
  build-system = [ python3.pkgs.setuptools ];
  dependencies = [
    python3.pkgs.msgspec
    yubikey-manager
  ];
  nativeCheckInputs =
    (with python3.pkgs; [
      openssh
      mypy
      pytestCheckHook
      pytest-cov
      pythonRuffCheckHook
    ])
    ++ lib.optional stdenv.hostPlatform.isLinux systemd;
  __darwinAllowLocalNetworking = true;
  preCheck = ''
    export PATH="$out/bin:$PATH"
    mypy src/ssh_device
  '';
  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [ openssh ])
  ];
  pythonImportsCheck = [ "ssh_device" ];
  meta = {
    description = "Resolve SSH identities to connected YubiKeys";
    license = lib.licenses.mit;
    mainProgram = "ssh-device";
    platforms = lib.platforms.linux ++ lib.platforms.darwin;
  };
}
