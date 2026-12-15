from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import cast

import httpx
from config_reconcile import Object
from config_reconcile.readiness import ready_get
from houndarr.bootstrap import bootstrap_non_web  # type: ignore[import-untyped]
from houndarr.clients._wire_models import SystemStatus  # type: ignore[import-untyped]
from houndarr.database import close_all_pools  # type: ignore[import-untyped]
from houndarr.repositories.instances import InstanceUpdate  # type: ignore[import-untyped]
from houndarr.services.instance_validation import (  # type: ignore[import-untyped]
    ConnectionCheck,
    type_mismatch_message,
)
from houndarr.services.instances import (  # type: ignore[import-untyped]
    Instance,
    InstanceType,
    create_instance,
    list_instances,
    update_instance,
)
from pydantic import TypeAdapter

from .models import SETTINGS, CurrentInstance, DesiredInstance, Interface
from .reconcile import BackendUnavailable


def verify_backend(interface: Interface, url: str, api_key: str) -> bool:
    # Houndarr's ping collapses authentication failures and startup errors into None.
    # Keep its status model and type checks, but retain HTTP errors when polling.
    version = "v1" if interface in {"lidarr", "readarr"} else "v3"
    try:
        with httpx.Client(
            base_url=url, headers={"X-Api-Key": api_key}, follow_redirects=False
        ) as client:
            response = ready_get(client, f"/api/{version}/system/status", timeout=120)
        status = SystemStatus.model_validate_json(response.content)
    except httpx.HTTPStatusError as error:
        raise BackendUnavailable(
            f"{interface} returned HTTP {error.response.status_code}"
        ) from error
    except TimeoutError:
        return False
    except (httpx.HTTPError, ValueError) as error:
        raise BackendUnavailable(f"Cannot verify {interface} API") from error

    check = ConnectionCheck(
        reachable=True,
        app_name=status.app_name,
        version=status.version,
        instance_name=status.instance_name,
    )
    if type_mismatch_message(check, _instance_type(interface)):
        raise BackendUnavailable(f"Unexpected application at {interface} endpoint")
    return True


def _instance_type(interface: Interface) -> InstanceType:
    return InstanceType(interface.replace("-", "_"))


def _typed_fields(fields: Object) -> Object:
    # Houndarr expects StrEnum objects when inserting search modes and order.
    # Keep the sparse field set so omitted settings never become updates.
    payload = TypeAdapter(InstanceUpdate).validate_python(fields)
    return {name: getattr(payload, name) for name in fields}


def _values(instance: Instance) -> Object:
    values = {
        **asdict(instance.missing),
        **asdict(instance.cutoff),
        **asdict(instance.upgrade),
        **asdict(instance.schedule),
    }
    for name, labels in asdict(instance.tag_filter).items():
        values[f"tag_filter_{name}"] = ",".join(labels)
    return {name: values[name] for name in SETTINGS["properties"]}


def _current(instance: Instance) -> CurrentInstance:
    return CurrentInstance(
        id=instance.core.id,
        name=instance.core.name,
        interface=cast(Interface, str(instance.core.type).replace("_", "-")),
        url=instance.core.url,
        api_key=instance.core.api_key,
        enabled=instance.core.enabled,
        values=_values(instance),
    )


# Houndarr exposes only browser forms for instance management. Use its
# service layer so it retains control of database migrations and encryption.
class HoundarrStore:
    def __init__(self, data_dir: str) -> None:
        _, _, self.master_key = bootstrap_non_web(data_dir)

    async def list(self) -> tuple[CurrentInstance, ...]:
        instances = await list_instances(master_key=self.master_key)
        return tuple(_current(instance) for instance in instances)

    async def verify(self, interface: Interface, url: str, api_key: str) -> bool:
        return await asyncio.to_thread(verify_backend, interface, url, api_key)

    async def create(self, desired: DesiredInstance, api_key: str, fields: Object) -> None:
        await create_instance(
            name=desired.display_name,
            type=_instance_type(desired.interface),
            url=desired.url,
            api_key=api_key,
            enabled=desired.enabled,
            master_key=self.master_key,
            **_typed_fields(fields),
        )

    async def update(self, instance_id: int, fields: Object) -> None:
        await update_instance(instance_id, master_key=self.master_key, **_typed_fields(fields))

    async def close(self) -> None:
        await close_all_pools()
