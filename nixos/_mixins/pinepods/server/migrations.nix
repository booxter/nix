{
  src,
  version,
  python3,
  makeWrapper,
  runCommand,
  sqlite,
}:
let
  python = python3.withPackages (ps: [
    ps.argon2-cffi
    ps.cryptography
  ]);
in
runCommand "pinepods-db-setup-${version}"
  {
    nativeBuildInputs = [ makeWrapper ];
  }
  ''
    mkdir -p "$out/lib/startup"
    cp -r ${src}/database_functions "$out/lib/"
    cp ${src}/startup/setup_database_new.py "$out/lib/startup/"
    makeWrapper ${python}/bin/python "$out/bin/pinepods-db-setup" \
      --add-flags "$out/lib/startup/setup_database_new.py"

    export DB_TYPE=sqlite DB_PATH="$TMPDIR/pinepods.db"
    "$out/bin/pinepods-db-setup"
    "$out/bin/pinepods-db-setup"
    ${sqlite}/bin/sqlite3 "$DB_PATH" 'PRAGMA integrity_check' | grep -qx ok
  ''
