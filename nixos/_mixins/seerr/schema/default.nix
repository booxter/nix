{
  callPackage,
  python3,
  runCommand,
  seerr,
  writeText,
}:

let
  generator = callPackage ./generator.nix { };

  # TypeScript 7 removed baseUrl, so resolve Seerr's aliases from the source tree.
  tsconfig = writeText "tsconfig.json" (
    builtins.toJSON {
      extends = "${seerr.src}/tsconfig.json";
      compilerOptions = {
        baseUrl = null;
        downlevelIteration = null;
        paths = {
          "@server/*" = [ "${seerr.src}/server/*" ];
          "@app/*" = [ "${seerr.src}/src/*" ];
        };
      };
    }
  );

  generated =
    runCommand "seerr-settings-schema-${seerr.version}"
      {
        nativeBuildInputs = [ generator ];

        passthru = {
          tests.freshness =
            runCommand "seerr-settings-schema-freshness"
              {
                nativeBuildInputs = [ (python3.withPackages (ps: [ ps.pyyaml ])) ];
              }
              ''
                diff -u ${./settings.json} ${generated}

                python - <<'PY'
                import json
                from pathlib import Path

                import yaml

                routes = yaml.safe_load(Path("${seerr.src}/seerr-api.yml").read_text())["paths"]
                resources = json.loads(Path("${../resources.json}").read_text())

                for name, resource in resources.items():
                    for method, path in [
                        ("get", resource["read"]),
                        (resource["method"].lower(), resource["write"]),
                    ]:
                        if method not in routes.get(path, {}):
                            raise SystemExit(f"Seerr resource {name}: missing API route {method.upper()} {path}")
                PY

                touch "$out"
              '';
        };
      }
      ''
        ts-json-schema-generator \
          --path ${seerr.src}/server/lib/settings/index.ts \
          --tsconfig ${tsconfig} \
          --type AllSettings \
          --no-type-check \
          --no-ref-encode \
          --out "$out"
        printf '\n' >> "$out"
      '';
in
generated
