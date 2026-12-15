from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx
import pytest
from config_reconcile.readiness import NotReady, probe_get, ready_get, wait_for


class Clock:
    now = 0.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_delayed_start_returns_first_usable_result() -> None:
    clock = Clock()

    def probe(timeout: float) -> str:
        if clock.now < 13.5:
            raise NotReady("unreachable")
        return "settings"

    assert wait_for(probe, clock=clock.time, sleep=clock.sleep) == "settings"
    assert clock.now == 14


def test_probe_time_and_sleep_share_deadline() -> None:
    clock = Clock()

    def probe(timeout: float) -> None:
        clock.sleep(min(0.75, timeout))
        raise NotReady("HTTP 503")

    with pytest.raises(TimeoutError, match="503"):
        wait_for(probe, timeout=2, clock=clock.time, sleep=clock.sleep)
    assert clock.now == 2


def test_permanent_errors_are_immediate() -> None:
    clock = Clock()

    def probe(timeout: float) -> None:
        raise ValueError("bad configuration")

    with pytest.raises(ValueError):
        wait_for(probe, clock=clock.time, sleep=clock.sleep)
    assert clock.now == 0


def test_only_transient_http_failures_are_retried() -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(int(self.path[1:]))
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with httpx.Client(base_url=url) as http:
                assert ready_get(http, "/200").is_success
                for status in (401, 403, 404):
                    with pytest.raises(httpx.HTTPStatusError):
                        ready_get(http, f"/{status}")
                with pytest.raises(NotReady):
                    probe_get(http, "/404", 1, retry_missing=True)
                with pytest.raises(NotReady):
                    probe_get(http, "/503", 1)
        finally:
            server.shutdown()
            thread.join()
    with httpx.Client(base_url=url) as http, pytest.raises(NotReady):
        probe_get(http, "/", 1)
