from config_reconcile import Object, difference, overlay

from .api import Api, as_object


def reconcile_settings(api: Api, settings: dict[str, Object], *, check: bool) -> list[str]:
    pending = []
    for path, desired in settings.items():
        current = as_object(api.get(path))
        changes = difference(current, desired)
        if not changes:
            continue

        pending.append(path)
        if check:
            continue

        # Jellyfin replaces the entire configuration on POST.
        api.post(path, overlay(current, changes))
        remaining = difference(as_object(api.get(path)), desired)
        if remaining:
            raise ValueError(f"Read-back differs for {path}: {', '.join(remaining)}")
    return pending
