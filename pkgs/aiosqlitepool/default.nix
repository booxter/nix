{
  fetchPypi,
  lib,
  python3Packages,
}:
python3Packages.buildPythonPackage rec {
  pname = "aiosqlitepool";
  version = "1.0.0";
  pyproject = true;

  src = fetchPypi {
    inherit pname version;
    hash = "sha256-OX95mT1/NKV0CTn7blL/KVY/rVxADvi3CZDmQzGVdAk=";
  };

  build-system = [ python3Packages.setuptools ];
  dependencies = [ python3Packages.aiosqlite ];

  pythonImportsCheck = [ "aiosqlitepool" ];

  # Use the repository updater's flake-aware fallback instead of the inherited script.
  passthru.updateScript = null;

  meta = {
    description = "Asyncio connection pool for aiosqlite";
    homepage = "https://github.com/slaily/aiosqlitepool";
    license = lib.licenses.mit;
    platforms = lib.platforms.unix;
  };
}
