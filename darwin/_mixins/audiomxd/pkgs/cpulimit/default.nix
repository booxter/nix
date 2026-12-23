{
  fetchFromGitHub,
  fetchpatch,
  lib,
  stdenv,
}:
# Drop this package once nixpkgs ships the fork with denji/cpulimit#6.
# The old 0.2 release miscounts CPU time on Apple silicon.
stdenv.mkDerivation (finalAttrs: {
  pname = "cpulimit";
  version = "1.0.3";

  src = fetchFromGitHub {
    owner = "denji";
    repo = "cpulimit";
    tag = finalAttrs.version;
    hash = "sha256-6J/Gpuv4tVnyZ7xHLTKF9aQsBObH5/415fqJw6A4/ww=";
  };

  # Apply the cap from the first sample. The upstream test uses a
  # test harness added after 1.0.3, so take only the fix.
  patches = [
    (fetchpatch {
      url = "https://github.com/denji/cpulimit/commit/7a968b54ba0a63c373ac064b28a9e9ea92d4dac1.patch";
      includes = [ "src/main.c" ];
      hash = "sha256-zNIwl0V1b7OECnZRAW7v08wqO+nZEZthS4FARU0ByDQ=";
    })
  ];

  installFlags = [ "PREFIX=$(out)" ];

  meta = {
    homepage = "https://github.com/denji/cpulimit";
    license = lib.licenses.gpl2Plus;
    mainProgram = "cpulimit";
    platforms = lib.platforms.darwin;
  };
})
