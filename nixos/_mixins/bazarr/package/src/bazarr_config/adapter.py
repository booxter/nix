import json
from dataclasses import dataclass, field
from typing import Protocol

from config_reconcile import Object, difference, overlay
from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter

type Form = dict[str, str | list[str]]


class Api(Protocol):
    def get(self, route: str) -> JsonValue: ...

    def save(self, form: Form) -> None: ...


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: dict[str, Object] = {}
    languages: list[str] | None = None
    profiles: dict[str, Object] = {}
    defaults: dict[str, str] = {}
    notifications: dict[str, bool] = {}


def rows(value: JsonValue) -> list[Object]:
    return TypeAdapter(list[Object]).validate_python(value)


def indexed(records: list[Object], key: str) -> dict[str, Object]:
    result = {}
    for record in records:
        name = record[key]
        if not isinstance(name, str) or name in result:
            raise ValueError(f"Invalid or duplicate Bazarr {key}")
        result[name] = record
    return result


def encode(value: JsonValue) -> str | list[str]:
    if isinstance(value, list):
        return [encode_item(item) for item in value] or [""]
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (str, int, float)):
        return str(value)
    raise ValueError("Unsupported Bazarr form value")


def encode_item(item: JsonValue) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, list) and len(item) == 2:
        source, destination = item
        if (
            isinstance(source, str)
            and isinstance(destination, str)
            and "," not in source + destination
        ):
            return f"{source},{destination}"
    raise ValueError("Invalid list entry or path mapping")


def profile_id(profile: Object) -> int:
    number = profile.get("profileId")
    if type(number) is not int:
        raise ValueError("Invalid Bazarr profile ID")
    return number


def merge_profiles(current: list[Object], desired: dict[str, Object]) -> dict[str, Object]:
    profiles = indexed(current, "name")
    ids = {profile_id(row) for row in current}
    if len(ids) != len(current):
        raise ValueError("Duplicate Bazarr profile ID")
    next_id = max(ids, default=0) + 1
    for name, changes in desired.items():
        if "profileId" in changes or "name" in changes:
            raise ValueError("Profile identity is managed by Bazarr")
        if name not in profiles:
            if not changes.get("items"):
                raise ValueError(f"New profile {name} requires language items")
            profiles[name] = {
                "profileId": next_id,
                "name": name,
                "cutoff": None,
                "mustContain": [],
                "mustNotContain": [],
                "originalFormat": 0,
                "tag": None,
            }
            next_id += 1
        profile = overlay(profiles[name], changes)
        items = rows(profile["items"])
        item_ids = {item["id"] for item in items}
        if len(item_ids) != len(items) or profile["cutoff"] not in (None, 65535, *item_ids):
            raise ValueError(f"Invalid language IDs or cutoff in {name}")
        profiles[name] = profile
    return profiles


@dataclass
class Plan:
    form: Form = field(default_factory=dict)
    original_profiles: list[Object] | None = None

    def profiles(self, api: Api, desired: Manifest, settings: dict[str, Object]) -> None:
        current = rows(api.get("languages/profiles"))
        profiles = merge_profiles(current, desired.profiles)
        for kind, name in desired.defaults.items():
            settings.setdefault("general", {})[f"{kind}_default_profile"] = profile_id(
                profiles[name]
            )

        # Bazarr deletes every profile missing from this field.
        merged = list(profiles.values())
        if merged != current:
            self.original_profiles = current
            self.form["languages-profiles"] = json.dumps(merged)

    def languages(self, api: Api, desired: list[str]) -> None:
        available = indexed(rows(api.get("languages")), "code2")
        enabled = {code for code, row in available.items() if row["enabled"]}
        if not desired or set(desired) - available.keys():
            raise ValueError("Expected a nonempty list of known Bazarr languages")
        if set(desired) != enabled:
            self.form["languages-enabled"] = desired

    def notifications(self, current: Object, desired: dict[str, bool]) -> None:
        providers = indexed(rows(current["providers"]), "name")
        changes = [
            json.dumps({**providers[name], "enabled": enabled})
            for name, enabled in desired.items()
            if providers[name]["enabled"] != enabled
        ]
        if changes:
            self.form["notifications-providers"] = changes


def preview(api: Api, desired: Manifest) -> Plan:
    plan = Plan()
    settings = {name: fields.copy() for name, fields in desired.settings.items()}
    if desired.languages is not None:
        plan.languages(api, desired.languages)
    if desired.profiles or desired.defaults:
        plan.profiles(api, desired, settings)

    current = TypeAdapter(dict[str, Object]).validate_python(api.get("settings"))
    if desired.notifications:
        plan.notifications(current["notifications"], desired.notifications)
    for section, fields in settings.items():
        if fields.keys() - current[section].keys():
            raise ValueError(f"Unknown Bazarr setting in {section}")
        for key, value in difference(current[section], fields).items():
            plan.form[f"settings-{section}-{key}"] = encode(value)
    return plan


def apply(api: Api, desired: Manifest, plan: Plan) -> None:
    if not plan.form:
        return
    if (
        plan.original_profiles is not None
        and api.get("languages/profiles") != plan.original_profiles
    ):
        raise ValueError("Bazarr profiles changed during reconciliation")
    api.save(plan.form)
    if preview(api, desired).form:
        raise ValueError("Bazarr read-back differs from the declaration")


def export(api: Api) -> Manifest:
    # Free-form strings and notification URLs can contain credentials.
    current = TypeAdapter(dict[str, Object]).validate_python(api.get("settings"))
    settings: dict[str, Object] = {
        section: {
            k: v for k, v in current[section].items() if isinstance(v, bool | int) and k != "apikey"
        }
        for section in ("general", "sonarr", "radarr")
    }
    settings["general"].pop("port", None)
    settings["general"].pop("auto_update", None)
    languages = indexed(rows(api.get("languages")), "code2")
    profiles = indexed(rows(api.get("languages/profiles")), "name")
    return Manifest(
        settings=settings,
        languages=sorted(code for code, row in languages.items() if row["enabled"]) or None,
        profiles={
            name: {key: value for key, value in row.items() if key not in {"name", "profileId"}}
            for name, row in profiles.items()
        },
    )
