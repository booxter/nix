from collections.abc import Callable, Sequence
from typing import Protocol

from pydantic import JsonValue

from .model import ApplyError, Object, Target


class Api(Protocol):
    def get(self, path: str) -> JsonValue: ...

    def write(self, method: str, path: str, body: Object) -> None: ...


def difference(current: Object, desired: Object) -> Object:
    changed: Object = {}
    for field, value in desired.items():
        previous = current.get(field)
        if isinstance(value, dict):
            children = difference(previous if isinstance(previous, dict) else {}, value)
            if children:
                changed[field] = children
        elif field not in current or previous != value:
            changed[field] = value
    return changed


def overlay(current: Object, changed: Object) -> Object:
    result = current.copy()
    for field, value in changed.items():
        previous = result.get(field)
        if isinstance(previous, dict) and isinstance(value, dict):
            result[field] = overlay(previous, value)
        else:
            result[field] = value
    return result


def changes(target: Target, current: Object) -> Object:
    # Jobs expose the saved schedule as cronSchedule on reads.
    observed = current.copy()
    for field, alias in target.resource.readFields.items():
        if alias in current:
            observed[field] = current[alias]
    return difference(observed, target.desired)


def pending_changes(api: Api, targets: Sequence[Target]) -> list[Target]:
    # Resolve every existing ID before writing. A stale declaration must never
    # create a new integration or silently attach to a different one.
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
            if resource.key:
                body.pop(resource.key, None)
            if resource.restart:
                mark_restart()
            api.write(resource.method, target.path, body)

    if pending:
        remaining = pending_changes(api, targets)
        if remaining:
            raise ApplyError(
                "Read-back differs for " + ", ".join(target.label for target in remaining)
            )
    return [target.label for target in pending]
