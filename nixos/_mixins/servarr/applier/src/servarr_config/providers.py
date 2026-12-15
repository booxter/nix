import hashlib
import hmac
from copy import deepcopy

from config_reconcile import Object

from .api import identifier, indexed, record
from .model import Target, credential


def private(field: Object) -> bool:
    return field.get("privacy") != "normal" or field.get("type") == "password"


def provider_template(target: Target, templates: list[Object]) -> Object:
    implementation = target.desired["implementation"]
    candidates = [item for item in templates if item["implementation"] == implementation]
    # Prowlarr returns a separate schema for each tracker, even when they
    # share an implementation. Prefer the generic template for URL-based ones.
    if implementation == "Cardigann":
        definition = record(target.desired["fields"])["definitionFile"]
        candidates = [
            item
            for item in candidates
            if indexed(item["fields"], "name")["definitionFile"]["value"] == definition
        ]
    elif len(candidates) > 1:
        candidates = [item for item in candidates if item.get("definitionName") == implementation]
    if len(candidates) != 1:
        raise ValueError(f"Missing or ambiguous schema for {target.label}")
    return deepcopy(candidates[0])


def fingerprint_key(target: Target, provider_id: int, name: str, key: bytes) -> str:
    identity = f"{target.route}/{provider_id}/{name}"
    if target.private:
        return hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()
    return identity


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
        value = source if target.private else credential(source).read_text().rstrip("\n")
        if "id" not in current:
            field["value"] = value
            continue
        identity = fingerprint_key(target, identifier(current["id"]), name, key)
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
