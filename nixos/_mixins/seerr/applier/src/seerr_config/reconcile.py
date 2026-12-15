from collections.abc import Callable, Sequence
from typing import Protocol

from config_reconcile import difference, overlay
from pydantic import JsonValue

from .model import ApplyError, Object, Target


class Api(Protocol):
    def get(self, path: str) -> JsonValue: ...

    def write(self, method: str, path: str, body: Object) -> None: ...


def changes(target: Target, current: Object) -> Object:
    # Jobs expose the saved schedule as cronSchedule on reads.
    observed = current.copy()
    for field, alias in target.resource.readFields.items():
        if alias in current:
            observed[field] = current[alias]
    return difference(observed, target.desired)


def pending_changes(api: Api, targets: Sequence[Target]) -> list[Target]:
    # Resolve all identities before writing to detect ambiguous integrations.
    snapshots = {path: api.get(path) for path in dict.fromkeys(t.resource.read for t in targets)}
    return [
        target
        for target in targets
        if changes(target, target.current(snapshots[target.resource.read]))
    ]


def reconcile(
    api: Api,
    targets: Sequence[Target],
    *,
    check: bool,
    mark_restart: Callable[[], None],
) -> list[str]:
    pending = pending_changes(api, targets)
    if check:
        return [target.label for target in pending]

    for target in pending:
        resource = target.resource
        # Replacement endpoints need the latest unmanaged values, including any
        # fields unknown to our schema and changes made by earlier writes.
        current = target.current(api.get(resource.read))
        changed = changes(target, current)
        if changed:
            body = overlay(current, changed) if resource.body == "overlayOnCurrent" else changed
            if resource.key == "name" and not current:
                api.write("POST", resource.read, body)
                continue
            if resource.key:
                body.pop("id", None)
            if resource.restart:
                mark_restart()
            api.write(resource.method, target.path(current), body)

    if pending:
        remaining = pending_changes(api, targets)
        if remaining:
            raise ApplyError(
                "Read-back differs for " + ", ".join(target.label for target in remaining)
            )
    return [target.label for target in pending]
