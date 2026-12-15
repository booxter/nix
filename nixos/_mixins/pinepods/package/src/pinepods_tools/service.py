from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from config_reconcile.readiness import wait_for

from .api import PinepodsApi
from .generated import CreateFirstAdminRequest


class PinepodsServiceError(RuntimeError):
    pass


def read_secret(path: Path) -> str:
    return path.read_text(encoding="utf-8").rstrip("\r\n")


def bootstrap_admin(
    api: PinepodsApi,
    request: CreateFirstAdminRequest,
    *,
    timeout: float,
    sleep: Callable[[float], None],
) -> int | None:
    try:
        status = wait_for(api.self_service_status, timeout=timeout, sleep=sleep)
    except TimeoutError as error:
        raise PinepodsServiceError("Timed out waiting for the PinePods setup API") from error
    if status.first_admin_created:
        return None
    return api.create_admin(request).user_id
