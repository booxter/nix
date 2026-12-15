from __future__ import annotations

from pathlib import Path
from typing import Protocol

from config_reconcile import Object, difference

from .models import CurrentInstance, DesiredInstance, Interface
from .settings import managed_settings


class ReconcileError(RuntimeError):
    pass


class InstanceConflict(ReconcileError):
    pass


class BackendUnavailable(ReconcileError):
    pass


class InstanceStore(Protocol):
    async def list(self) -> tuple[CurrentInstance, ...]: ...

    async def verify(self, interface: Interface, url: str, api_key: str) -> bool: ...

    async def create(
        self,
        desired: DesiredInstance,
        api_key: str,
        fields: Object,
    ) -> None: ...

    async def update(self, instance_id: int, fields: Object) -> None: ...

    async def close(self) -> None: ...


def read_api_key(credentials_directory: Path, desired: DesiredInstance) -> str:
    source = credentials_directory / desired.credential.name
    try:
        value = source.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as error:
        raise ReconcileError(f"cannot read API credential for {desired.key}") from error
    if not value:
        raise ReconcileError(f"API credential for {desired.key} is empty")
    return value


def find_existing(
    desired: DesiredInstance, current: tuple[CurrentInstance, ...]
) -> CurrentInstance | None:
    endpoint_matches = [
        instance
        for instance in current
        if instance.interface == desired.interface
        and instance.url.rstrip("/") == desired.url.rstrip("/")
    ]
    if len(endpoint_matches) > 1:
        raise InstanceConflict(f"multiple Houndarr instances use the endpoint for {desired.key}")
    if endpoint_matches:
        return endpoint_matches[0]
    name_matches = [
        instance
        for instance in current
        if instance.interface == desired.interface and instance.name == desired.display_name
    ]
    if len(name_matches) > 1:
        raise InstanceConflict(f"multiple Houndarr instances use the name for {desired.key}")
    if name_matches:
        return name_matches[0]
    return None


async def reconcile_instances(
    store: InstanceStore,
    desired_instances: tuple[DesiredInstance, ...],
    credentials_directory: Path,
) -> int:
    try:
        current = await store.list()
        claimed_ids: set[int] = set()
        changed = 0
        for desired in desired_instances:
            api_key = read_api_key(credentials_directory, desired)
            if not await store.verify(desired.interface, desired.url, api_key):
                raise BackendUnavailable(f"{desired.key} API did not become ready")
            existing = find_existing(desired, current)
            settings = managed_settings(desired.settings, existing.values if existing else {})
            if existing is None:
                await store.create(desired, api_key, settings)
                changed += 1
                continue
            if existing.id in claimed_ids:
                raise InstanceConflict(
                    f"multiple declarations adopt Houndarr instance {existing.id}"
                )
            claimed_ids.add(existing.id)
            wanted: Object = {
                "name": desired.display_name,
                "type": desired.interface.replace("-", "_"),
                "url": desired.url,
                "api_key": api_key,
                "enabled": desired.enabled,
                **settings,
            }
            identity: Object = {
                "name": existing.name,
                "type": existing.interface.replace("-", "_"),
                "url": existing.url,
                "api_key": existing.api_key,
                "enabled": existing.enabled,
                **existing.values,
            }
            updates = difference(identity, wanted)
            if existing.url.rstrip("/") == desired.url.rstrip("/"):
                updates.pop("url", None)
            if updates:
                await store.update(existing.id, updates)
                changed += 1
        return changed
    finally:
        await store.close()
