from copy import deepcopy
from dataclasses import dataclass, field, replace

from config_reconcile import Object, difference, overlay
from pydantic import JsonValue

from .api import Api, MovieApi, identifier, indexed, record, rows
from .model import Manifest, MovieProfiles, Schema, Target, identity
from .profiles import Profiles
from .providers import provider_template, update_fields, update_scores


def reconcile_movies(api: MovieApi, policy: MovieProfiles, *, check: bool) -> int:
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
    for movie in api.movies():
        inside = movie.path.is_relative_to(policy.root)
        profile = (variants if inside else defaults).get(movie.qualityProfileId)
        if profile is not None:
            changes.setdefault(profile, []).append(movie.id)

    # Finish validating the entire stream before applying any assignments.
    if not check:
        for profile_id, ids in changes.items():
            api.save("movie/editor", {"movieIds": ids, "qualityProfileId": profile_id})
        if changes and reconcile_movies(api, policy, check=True):
            raise ValueError("Movie profile assignments did not converge")
    return sum(map(len, changes.values()))


@dataclass
class Plan:
    api: Api
    profiles: Profiles = field(init=False)
    snapshots: dict[str, JsonValue] = field(default_factory=dict)
    missing_tags: set[str] = field(default_factory=set)
    new_formats: set[str] = field(default_factory=set)
    templates: dict[str, list[Object]] = field(default_factory=dict)
    writes: list[tuple[Target, Object]] = field(default_factory=list)
    fingerprints: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.profiles = Profiles(self.api)

    def snapshot(self, route: str) -> JsonValue:
        if route not in self.snapshots:
            self.snapshots[route] = self.api.get(route)
        return self.snapshots[route]

    def resolve(self, target: Target, config: Manifest) -> Target:
        desired = target.desired.copy()
        if "qualityProfile" in desired:
            name = str(desired.pop("qualityProfile"))
            profiles = indexed(self.snapshot("qualityprofile"), "name")
            if name in profiles:
                desired["qualityProfileId"] = profiles[name]["id"]
            elif name not in config.resources.get("qualityprofile", {}):
                raise ValueError(f"Unknown quality profile for {target.label}")
        if "tagNames" in desired:
            names = desired.pop("tagNames")
            if not isinstance(names, list):
                raise ValueError(f"Invalid tags for {target.label}")
            tags = indexed(self.snapshot("tag"), "label")
            self.missing_tags.update(str(n) for n in names if str(n) not in tags)
            desired["tags"] = [tags[str(n)]["id"] for n in names if str(n) in tags]
        return replace(target, desired=desired)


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
                plan.templates[target.route] = rows(plan.api.get(f"{target.route}/schema"))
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


def create_dependencies(plan: Plan) -> list[tuple[Target, Object]]:
    # Replan after each creation stage to obtain server-assigned IDs.
    # Creating formats also changes the score table of every profile.
    dependencies = {"tag", "rootfolder", "customformat"}
    if not plan.new_formats:
        dependencies.add("qualityprofile")
    created = []
    names: dict[str, set[str]] = {}
    for target, body in plan.writes:
        if target.route in dependencies and target.name and "id" not in body:
            plan.api.save(target.route, body)
            names.setdefault(target.route, set()).add(target.name)
            created.append((target, body))
    for route, expected in names.items():
        if expected - indexed(plan.api.get(route), identity(route)).keys():
            raise ValueError(f"Missing {route} after creation")
    return created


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
    plan = Plan(api)
    for target in sorted(targets(config), key=lambda t: t.route != "customformat"):
        properties = schema.properties(target.route)
        allowed = set(properties)
        if "implementation" in allowed:
            allowed.add("secretValues" if target.private else "secretFiles")
        if target.desired.keys() - allowed:
            raise ValueError(f"Unsupported settings for {target.label}")
        current = select(target, plan.snapshot(target.route))
        prepare(plan.resolve(target, config), current, previous, plan, key)

    for label in sorted(plan.missing_tags - config.resources.get("tag", {}).keys()):
        plan.writes.append((Target("tag", label, {}, private=True), {"label": label}))

    if not check:
        if dependencies := create_dependencies(plan):
            result = reconcile(api, schema, config, check=False, previous=previous, key=key)
            result.writes[:0] = dependencies
            return result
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
