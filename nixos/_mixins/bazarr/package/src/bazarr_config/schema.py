"""Read Dynaconf validators without importing Bazarr or initializing its database."""

import argparse
import ast
import json
from pathlib import Path
from typing import TypedDict

from pydantic import JsonValue

type Node = dict[str, JsonValue]


class Schema(TypedDict):
    version: str
    secrets: list[str]
    properties: dict[str, Node]


# Authentication and process settings belong to the startup configuration.
EXCLUDED = {
    "general.ip",
    "general.port",
    "general.hostname",
    "general.base_url",
    "general.branch",
    "general.auto_update",
    "general.flask_secret_key",
    "general.subzero_mods",
    "general.postprocessing_cmd",
    "translator.gemini_keys",
}
CREDENTIALS = ("password", "apikey", "key", "token", "cookies", "passkey", "username", "email")


def field_schema(name: str, args: dict[str, ast.expr]) -> Node | None:
    kind = ast.unparse(args["is_type_of"])
    if kind == "list":
        item: Node = {"type": "string"}
        if name.startswith("general.path_mappings"):
            item = {"type": "array", "items": item}
        return {"type": "array", "items": item}

    types = {"str": "string", "int": "integer", "bool": "boolean", "(int, float)": "number"}
    if name in {"general.serie_default_profile", "general.movie_default_profile"}:
        return {"type": "integer"}
    if kind not in types:
        return None

    result: Node = {"type": types[kind]}
    for key, prop in [("gte", "minimum"), ("lte", "maximum"), ("is_in", "enum")]:
        if key in args:
            try:
                result[prop] = ast.literal_eval(args[key])
            except ValueError:
                # Some schedules include computed constants. Keep their base type.
                continue
    return result


def extract(source: str, version: str) -> Schema:
    settings: dict[str, Node] = {}
    secrets = []
    for call in ast.walk(ast.parse(source)):
        if not isinstance(call, ast.Call) or ast.unparse(call.func) != "Validator":
            continue
        name: str = ast.literal_eval(call.args[0])
        section, key = name.split(".", 1)
        if section in {"auth", "postgresql", "plex"} or name in EXCLUDED or "." in key:
            continue
        if key.endswith(CREDENTIALS):
            secrets.append(name)
            continue
        field = field_schema(name, {k.arg: k.value for k in call.keywords if k.arg})
        if field:
            settings.setdefault(section, {})[key] = field
    if not settings:
        raise ValueError("No Bazarr settings found")
    return {
        "version": version,
        "secrets": sorted(secrets),
        "properties": {
            section: {"type": "object", "properties": fields}
            for section, fields in settings.items()
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("version")
    args = parser.parse_args(argv)
    print(json.dumps(extract(args.source.read_text(), args.version), indent=2, sort_keys=True))
