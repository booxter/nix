from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from config_reconcile import Object, difference, overlay
from pydantic import JsonValue

from .api import Api, identifier, indexed, record, rows
from .model import Manifest, MovieProfiles, Schema, Target, identity
from .profiles import Profiles
from .providers import provider_template, update_fields, update_scores


def reconcile_movies(api: Api, policy: MovieProfiles, *, check: bool) -> int:
    profiles = indexed(api.get("qualityprofile"), "name")
    variants = {
        identifier(profiles[src]["id"]): identifier(profiles[dst]["id"])
        for src, dst in policy.variants.items()
    }
    defaults = {dst: src for src, dst in variants.items()}
    if len(defaults) != len(variants) or defaults.keys() & variants.keys():
        raise ValueError("Movie profile variants must form distinct pairs")

    # Only change paired profiles. Leave explicit choices such as Russian Audio alone.
    changes: dict[int, list[JsonValue]] = {}
    for movie in rows(api.get("movie")):
        inside = Path(str(movie["path"])).is_relative_to(policy.root)
        profile = (variants if inside else defaults).get(identifier(movie["qualityProfileId"]))
        if profile is not None:
            changes.setdefault(profile, []).append(movie["id"])

    if not check:
        for profile_id, ids in changes.items():
            api.save("movie/editor", {"movieIds": ids, "qualityProfileId": profile_id})
        if changes and reconcile_movies(api, policy, check=True):
            raise ValueError("Movie profile assignments did not converge")
    return sum(map(len, changes.values()))


@dataclass
class Plan:
    profiles: Profiles
    new_formats: set[str] = field(default_factory=set)
    templates: dict[str, list[Object]] = field(default_factory=dict)
    writes: list[tuple[Target, Object]] = field(default_factory=list)
    fingerprints: dict[str, str] = field(default_factory=dict)


def targets(config: Manifest) -> list[Target]:
    return [
        Target(f"config/{section}", None, values)
        for section, values in config.settings.items()
        if values
    ] + [
        Target(route, name, values, private=route in config.resourceFiles)
        for route, entries in config.resources.items()
        for name, values in entries.items()
    ]


def select(target: Target, snapshot: JsonValue) -> Object | None:
    if target.name is None:
        return record(snapshot)
    return indexed(snapshot, identity(target.route)).get(target.name)


def prepare(
    target: Target,
    current: Object | None,
    previous: dict[str, str],
    plan: Plan,
    key: bytes,
) -> None:
    desired = target.desired.copy()
    if current is None and target.route in {"tag", "rootfolder"}:
        plan.writes.append((target, {identity(target.route): target.name, **desired}))
        return

    if current is None:
        if "implementation" in desired:
            if target.route not in plan.templates:
                plan.templates[target.route] = rows(plan.profiles.api.get(f"{target.route}/schema"))
            body = provider_template(target, plan.templates[target.route])
        elif target.route == "qualityprofile" and "items" in desired:
            body = deepcopy(plan.profiles.template)
        elif target.route == "customformat" and desired.get("specifications") and target.name:
            body = {"specifications": []}
            plan.new_formats.add(target.name)
        else:
            raise ValueError(f"Missing {target.label}")
        body.pop("id", None)
        body["name"] = target.name
    elif type(current.get("id")) is not int:
        raise ValueError(f"Missing ID for {target.label}")
    else:
        body = deepcopy(current)
    if target.route == "qualityprofile":
        plan.profiles.resolve(desired)
    if "implementation" in body:
        if desired.pop("implementation", None) != body["implementation"]:
            raise ValueError(f"Wrong implementation for {target.label}")
        update_fields(
            target,
            body,
            record(desired.pop("fields", {})),
            record(desired.pop("secretValues" if target.private else "secretFiles", {})),
            previous,
            plan.fingerprints,
            key,
        )
    if "scores" in desired:
        scores = record(desired.pop("scores"))
        update_scores(body, {k: v for k, v in scores.items() if k not in plan.new_formats})
    if "specifications" in desired:
        plan.profiles.rules(body, record(desired.pop("specifications")))

    changes = difference(body, desired)
    if changes or body != current:
        plan.writes.append((target, overlay(body, changes)))


def reconcile(
    api: Api,
    schema: Schema,
    config: Manifest,
    *,
    check: bool,
    previous: dict[str, str],
    key: bytes,
) -> Plan:
    # Resolve all names before writing so a stale reference cannot partially apply policy.
    plan = Plan(Profiles(api))
    snapshots: dict[str, JsonValue] = {}
    for target in sorted(targets(config), key=lambda t: t.route != "customformat"):
        properties = schema.properties(target.route)
        allowed = set(properties)
        if "implementation" in allowed:
            allowed.add("secretValues" if target.private else "secretFiles")
        if target.desired.keys() - allowed:
            raise ValueError(f"Unsupported settings for {target.label}")
        if target.route not in snapshots:
            snapshots[target.route] = api.get(target.route)
        current = select(target, snapshots[target.route])
        prepare(target, current, previous, plan, key)

    if not check:
        # Creating formats assigns IDs and changes every profile's score table.
        # Re-read those tables before submitting any profiles.
        if plan.new_formats:
            for target, body in plan.writes:
                if target.route == "customformat":
                    api.save(target.route, body)
            if plan.new_formats - indexed(api.get("customformat"), "name").keys():
                raise ValueError("Missing custom formats after creation")
            return reconcile(api, schema, config, check=False, previous=previous, key=key)
        for target, body in plan.writes:
            created = api.save(target.route, body)
            if created is not None:
                # The fingerprint is tied to the server-assigned provider ID.
                body["id"] = created
                secrets = target.desired.get(
                    "secretValues" if target.private else "secretFiles", {}
                )
                update_fields(target, body, {}, record(secrets), {}, plan.fingerprints, key)
        if plan.writes:
            remaining = reconcile(
                api, schema, config, check=True, previous=plan.fingerprints, key=key
            )
            if remaining.writes:
                raise ValueError(f"Read-back differs for {remaining.writes[0][0].label}")
    return plan
