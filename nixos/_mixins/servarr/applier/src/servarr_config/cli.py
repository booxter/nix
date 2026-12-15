import argparse
import json
import sys
from pathlib import Path

import httpx
from pydantic import TypeAdapter, ValidationError

from .api import Client
from .export import export_config
from .model import Manifest, Schema
from .reconcile import reconcile, reconcile_movies


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", required=True, type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--export", action="store_true")
    args = parser.parse_args(argv)

    try:
        schema = Schema.model_validate_json(args.schema.read_bytes())
        config = Manifest.model_validate_json(args.config.read_bytes())
        key = args.api_key.read_text().strip()
        with httpx.Client(
            base_url=args.url + schema.prefix,
            headers={"X-Api-Key": key},
            timeout=60,
            trust_env=False,
        ) as http:
            api = Client(http)
            if args.export:
                exported = export_config(api, schema, omit=frozenset(config.resourceFiles))
                print(
                    exported.model_dump_json(indent=2, exclude={"resourceFiles", "movieProfiles"})
                )
                return 0

            state: Path = args.state
            previous = {}
            if state.exists():
                previous = TypeAdapter(dict[str, str]).validate_json(state.read_bytes())
            config.load_collections(schema)
            plan = reconcile(
                api, schema, config, check=args.check, previous=previous, key=key.encode()
            )
            movies = 0
            if config.movieProfiles and not (args.check and plan.writes):
                movies = reconcile_movies(api, config.movieProfiles, check=args.check)
                if movies:
                    print(f"{movies} movie profile changes")
            for target, _ in plan.writes:
                if args.check and target.private:
                    print(f"{target.route}/{target.name}")
                else:
                    print(target.label)
            if args.check:
                return 2 if plan.writes or movies else 0
            if previous != plan.fingerprints:
                temp = state.with_suffix(".tmp")
                temp.write_text(json.dumps(plan.fingerprints))
                temp.replace(state)
            return 0
    except (ValidationError, KeyError, UnicodeError):
        print("Invalid Servarr configuration or API response", file=sys.stderr)
    except (ValueError, OSError, httpx.HTTPError) as error:
        print(error, file=sys.stderr)
    return 1
