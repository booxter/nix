{
  aiosqlitepool,
  coreutils,
  fetchFromGitHub,
  fetchpatch,
  fetchPnpmDeps,
  lib,
  nodejs_26,
  pnpm_12,
  pnpmConfigHook,
  python3Packages,
  tzdata,
}:
let
  pnpm = pnpm_12.override { nodejs-slim = nodejs_26; };
in
python3Packages.buildPythonApplication (finalAttrs: {
  pname = "houndarr";
  version = "1.15.0";
  pyproject = true;

  src = fetchFromGitHub {
    owner = "av1155";
    repo = "houndarr";
    tag = "v${finalAttrs.version}";
    hash = "sha256-Z13YP6O+rr96muirCN6glAuMLo8xx+iGMsMXUoiypWg=";
  };

  patches = [
    # The timezone tests must preserve TZDIR for libc inside the Nix sandbox.
    ../../patches/houndarr-test-zone-database.patch

    # TODO: Drop this revert, the FastAPI relaxation and the test exclusion
    # once nixpkgs has FastAPI >= 0.164. Keep the log escaping in hunk 3.
    (fetchpatch {
      url = "https://github.com/av1155/houndarr/commit/a91a42ad16c1f84d5eb196829afe4a55bc2e6ad9.patch";
      hash = "sha256-9QVwm1ekzn48z+COEorhwy/jIvlldx2MJnrAOI2G+yg=";
      includes = [ "src/houndarr/app.py" ];
      hunks = [
        1
        2
      ];
      revert = true;
    })
  ];

  pnpmDeps = fetchPnpmDeps {
    inherit (finalAttrs) pname src version;
    inherit pnpm;
    fetcherVersion = 5;
    hash = "sha256-JpHOcTsCjc6nzwTyMMDgQJOpN5Bp+ObjwNEjbgkAbRA=";
  };

  nativeBuildInputs = [
    nodejs_26
    pnpm
    pnpmConfigHook
  ];

  build-system = [ python3Packages.hatchling ];

  dependencies = with python3Packages; [
    aiosqlite
    aiosqlitepool
    async-lru
    bcrypt
    click
    cryptography
    fastapi
    httpx
    itsdangerous
    jinja2
    markupsafe
    pydantic
    python-multipart
    starlette
    uvicorn
  ];

  # Houndarr tracks newer compatible releases than the pinned nixpkgs
  # snapshot currently carries. Its upstream suite is run below against the
  # exact nixpkgs dependency set before the package is accepted.
  pythonRelaxDeps = [
    "aiosqlite"
    "async-lru"
    "click"
    "cryptography"
    "fastapi"
    "python-multipart"
    "starlette"
    "uvicorn"
  ];

  preBuild = ''
    pnpm build-css
  '';
  postInstall = ''
    # Houndarr resolves VERSION three parents above houndarr/__init__.py. The
    # container layout keeps it there naturally; reproduce that wheel runtime
    # layout under the Python prefix.
    install -Dm644 VERSION "$out/${builtins.dirOf python3Packages.python.sitePackages}/VERSION"
  '';

  nativeCheckInputs = with python3Packages; [
    httpx2
    pytest-asyncio
    pytest-xdist
    pytestCheckHook
    respx
  ];
  pytestFlags = [
    "tests"
    "--ignore=tests/e2e_browser"
    # FastAPI on 26.11 lacks max_body_size.
    "--deselect=tests/test_request_limits.py::test_a_large_post_is_refused"
    # The Helm chart is a separate distribution, not part of this package.
    "--ignore=tests/test_helm_chart.py"
  ];
  preCheck = ''
    substituteInPlace tests/test_entrypoint.py \
      --replace-fail /usr/bin/tr ${coreutils}/bin/tr

    export TZDIR="${tzdata}/share/zoneinfo"
    export PYTHONTZPATH="$TZDIR"

    # Upstream's repository-invariant tests intentionally locate source files
    # relative to the imported houndarr module, so prefer the unpacked tree
    # over the already-installed wheel during pytestCheckPhase.
    export PYTHONPATH="$PWD/src:$PYTHONPATH"
  '';

  pythonImportsCheck = [ "houndarr" ];

  passthru.updateScript = [ ./update.sh ];

  meta = {
    description = "Polite missing, cutoff, and upgrade searches for Arr applications";
    homepage = "https://github.com/av1155/houndarr";
    changelog = "https://github.com/av1155/houndarr/releases/tag/v${finalAttrs.version}";
    license = lib.licenses.agpl3Only;
    mainProgram = "houndarr";
    platforms = lib.platforms.linux;
  };
})
