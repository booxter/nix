import hashlib
import hmac
import os
from pathlib import Path

from config_reconcile import Object

from .api import indexed, record
from .model import Target


def private(field: Object) -> bool:
    return field.get("privacy") != "normal" or field.get("type") == "password"


def update_fields(
    target: Target,
    current: Object,
    desired: Object,
    secrets: Object,
    previous: dict[str, str],
    fingerprints: dict[str, str],
    key: bytes,
) -> None:
    fields = indexed(current.get("fields"), "name")
    for name, value in desired.items():
        field = fields.get(name)
        if field is None:
            raise ValueError(f"Unknown field: {target.label}.{name}")
        if private(field) or name in secrets:
            raise ValueError(f"Use secretFiles for {target.label}.{name}")
        if field.get("type") == "checkbox" and not isinstance(value, bool):
            raise ValueError(f"Expected a boolean for {target.label}.{name}")
        field["value"] = value

    # Passwords and API keys come back masked. Reapply on file changes,
    # replacement of a provider, or loss of the last successful write marker.
    for name, source in secrets.items():
        field = fields.get(name)
        if field is None or not isinstance(source, str):
            raise ValueError(f"Invalid credential: {target.label}.{name}")
        path = Path(source)
        if directory := os.getenv("CREDENTIALS_DIRECTORY"):
            path = Path(directory) / hashlib.sha256(source.encode()).hexdigest()
        value = path.read_text().rstrip("\n")
        identity = f"{target.route}/{current['id']}/{name}"
        digest = hmac.new(key, value.encode(), hashlib.sha256).hexdigest()
        fingerprints[identity] = digest
        if previous.get(identity) != digest or not field.get("value"):
            field["value"] = value


def update_scores(current: Object, scores: Object) -> None:
    formats = indexed(current.get("formatItems"), "name")
    for name, score in scores.items():
        if name not in formats or type(score) is not int:
            raise ValueError(f"Invalid custom format score: {name}")
        formats[name]["score"] = score


def update_specifications(current: Object, desired: Object) -> None:
    specs = indexed(current.get("specifications"), "name")
    for name, value in desired.items():
        if name not in specs:
            raise ValueError(f"Unknown custom format specification: {name}")
        spec = specs[name]
        update = record(value).copy()
        fields = indexed(spec.get("fields"), "name")
        for field, setting in record(update.pop("fields", {})).items():
            if field not in fields:
                raise ValueError(f"Unknown specification field: {field}")
            fields[field]["value"] = setting
        spec.update(update)
