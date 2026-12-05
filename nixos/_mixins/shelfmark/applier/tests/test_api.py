import pytest
from conftest import ServerState
from shelfmark_config.api import ApiError, Client


def test_http_get_and_update(server: ServerState) -> None:
    server.response = {
        "tabs": [{"name": "general", "fields": [{"key": "ENABLED", "value": False}]}]
    }
    client = Client(server.url, "api-secret", attempts=1, interval=0)
    assert client.get_settings()["general"]["ENABLED"].value is False
    assert client.update("general", {"ENABLED": True}) == {"ENABLED"}
    assert server.requests == [
        ("GET", "/api/settings", "api-secret", None),
        ("PUT", "/api/settings/general", "api-secret", {"ENABLED": True}),
    ]


@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_do_not_expose_server_response(server: ServerState, status: int) -> None:
    server.status = status
    server.response = {"error": "sensitive server detail"}
    with pytest.raises(ApiError) as error:
        Client(server.url, "api-secret", attempts=1).get_settings()
    assert str(status) in str(error.value)
    assert "sensitive" not in str(error.value)
    assert "api-secret" not in str(error.value)


@pytest.mark.parametrize("response", [{}, {"tabs": "wrong"}, {"tabs": [{"name": "tab"}]}])
def test_malformed_settings_are_rejected(server: ServerState, response: object) -> None:
    server.response = response
    with pytest.raises(ApiError, match="Invalid settings response"):
        Client(server.url, "key", attempts=1).get_settings()


def test_unavailable_server_retries_then_fails(server: ServerState) -> None:
    server.status = 503
    server.response = {"message": "sensitive server detail"}
    with pytest.raises(ApiError, match="did not become ready") as error:
        Client(server.url, "key", attempts=2, interval=0).get_settings()
    assert len(server.requests) == 2
    assert "sensitive" not in str(error.value)


@pytest.mark.parametrize(
    "status,response",
    [
        (400, {"message": "secret"}),
        (200, {"success": False, "updated": [], "message": "secret"}),
        (200, {"updated": "secret"}),
    ],
)
def test_update_errors_do_not_expose_response(
    server: ServerState, status: int, response: object
) -> None:
    server.update_status = status
    server.update_response = response
    with pytest.raises(ApiError) as error:
        Client(server.url, "key", attempts=1).update("tab", {"PASSWORD": "private"})
    assert "secret" not in str(error.value)
    assert "private" not in str(error.value)
