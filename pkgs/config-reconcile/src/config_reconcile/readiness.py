"""Bound startup polling to read-only probes. Never retry a reconciliation."""

import time
from collections.abc import Callable

import httpx


class NotReady(Exception):
    """A transient startup condition. Keep the reason safe to log."""


def wait_for[T](
    probe: Callable[[float], T],
    *,
    timeout: float = 60,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Return the first successful read, giving each probe a bounded I/O timeout."""
    deadline = clock() + timeout
    remaining = timeout
    while True:
        try:
            return probe(min(5, max(0.001, remaining)))
        except NotReady as error:
            remaining = deadline - clock()
            if remaining > 0:
                sleep(min(1, remaining))
                remaining = deadline - clock()
            if remaining <= 0:
                raise TimeoutError(f"API did not become ready: {error}") from error


def probe_get(
    client: httpx.Client, path: str, timeout: float, *, retry_missing: bool = False
) -> httpx.Response:
    try:
        response = client.get(path, timeout=timeout)
    except (httpx.NetworkError, httpx.TimeoutException, httpx.RemoteProtocolError) as error:
        raise NotReady("unreachable") from error
    if response.is_server_error or (retry_missing and response.status_code == 404):
        raise NotReady(f"HTTP {response.status_code}")
    return response.raise_for_status()


def ready_get(client: httpx.Client, path: str, *, timeout: float = 60) -> httpx.Response:
    return wait_for(lambda budget: probe_get(client, path, budget), timeout=timeout)
