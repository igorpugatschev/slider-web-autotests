from __future__ import annotations

import httpx
import pytest

from utils import api_steps


class _RecordingClient:
    """Подставной клиент: запоминает аргументы вызова и возвращает заданный ответ."""

    def __init__(self, response: httpx.Response):
        self.response = response
        self.calls: list[tuple[str, tuple, dict]] = []

    def _record(self, name: str, args: tuple, kwargs: dict) -> httpx.Response:
        self.calls.append((name, args, kwargs))
        return self.response

    def get(self, *args, **kwargs):
        return self._record("get", args, kwargs)

    def post(self, *args, **kwargs):
        return self._record("post", args, kwargs)

    def put(self, *args, **kwargs):
        return self._record("put", args, kwargs)

    def delete(self, *args, **kwargs):
        return self._record("delete", args, kwargs)


def test_authorized_get_sends_bearer_header():
    client = _RecordingClient(httpx.Response(200))

    api_steps.authorized_get(client, "/admin/users_list", "token-value")

    name, args, kwargs = client.calls[0]
    assert name == "get"
    assert args == ("/admin/users_list",)
    assert kwargs["headers"] == {"Authorization": "Bearer token-value"}


def test_authorized_post_forwards_json_body():
    client = _RecordingClient(httpx.Response(200))

    api_steps.authorized_post(client, "/api/v1/roles/user", "token-value", json={"role": "user"})

    name, args, kwargs = client.calls[0]
    assert name == "post"
    assert args == ("/api/v1/roles/user",)
    assert kwargs["json"] == {"role": "user"}
    assert kwargs["headers"] == {"Authorization": "Bearer token-value"}


def test_authorized_get_forwards_query_parameters():
    client = _RecordingClient(httpx.Response(200))

    api_steps.authorized_get(client, "/api/v1/admin/subscription/detail", "token-value", params={"page": 1})

    _, _, kwargs = client.calls[0]
    assert kwargs["params"] == {"page": 1}
    assert "Authorization" in kwargs["headers"]


def test_authorized_get_rejects_empty_token():
    client = _RecordingClient(httpx.Response(200))

    with pytest.raises(ValueError):
        api_steps.authorized_get(client, "/admin/users_list", "")
    assert client.calls == []


def test_expect_status_accepts_allowed_code():
    api_steps.expect_status(httpx.Response(422), (200, 422))


def test_expect_status_reports_actual_and_allowed_codes():
    with pytest.raises(AssertionError) as error:
        api_steps.expect_status(httpx.Response(500), (200, 422))

    message = str(error.value)
    assert "500" in message
    assert "200" in message and "422" in message


def test_expect_status_skips_absent_route():
    with pytest.raises(pytest.skip.Exception):
        api_steps.expect_status(httpx.Response(501), (200,))


def test_expect_status_keeps_domain_404_as_assertion():
    response = httpx.Response(404, json={"detail": "Пользователь не найден"})

    with pytest.raises(AssertionError):
        api_steps.expect_status(response, (200,))


def test_expect_status_names_route_when_request_is_available():
    request = httpx.Request("POST", "https://staging.example.internal/api/v1/admin/blocked_users")
    response = httpx.Response(500, request=request)

    with pytest.raises(AssertionError) as error:
        api_steps.expect_status(response, (200,))

    assert "POST" in str(error.value)
    assert "/api/v1/admin/blocked_users" in str(error.value)


def test_authorized_get_merges_extra_headers():
    client = _RecordingClient(httpx.Response(200))

    api_steps.authorized_get(
        client,
        "/pptx_to_web/api/status",
        "token-value",
        headers={"x-upload-uid": "non-existent-uid-12345"},
    )

    _, _, kwargs = client.calls[0]
    assert kwargs["headers"] == {
        "Authorization": "Bearer token-value",
        "x-upload-uid": "non-existent-uid-12345",
    }


def test_authorized_put_sends_bearer_header():
    client = _RecordingClient(httpx.Response(200))

    api_steps.authorized_put(client, "/api/v1/user", "token-value", json={"name": "Тест"})

    name, args, kwargs = client.calls[0]
    assert name == "put"
    assert args == ("/api/v1/user",)
    assert kwargs["headers"] == {"Authorization": "Bearer token-value"}
    assert kwargs["json"] == {"name": "Тест"}


def test_authorized_delete_sends_bearer_header():
    client = _RecordingClient(httpx.Response(200))

    api_steps.authorized_delete(client, "/api/v1/subscription", "token-value")

    name, args, kwargs = client.calls[0]
    assert name == "delete"
    assert args == ("/api/v1/subscription",)
    assert kwargs["headers"] == {"Authorization": "Bearer token-value"}


def test_first_presentation_id_or_skip_reads_first_item():
    response = httpx.Response(200, json={"data": [{"id": 42}, {"id": 43}]})
    client = _RecordingClient(response)

    presentation_id = api_steps.first_presentation_id_or_skip(client, "token-value")

    assert presentation_id == 42
    _, _, kwargs = client.calls[0]
    assert kwargs["params"] == {"title": "my", "page": 1, "limit": 1}


def test_first_presentation_id_or_skip_reads_alternative_payload_keys():
    response = httpx.Response(200, json={"items": [{"id": 7}]})
    client = _RecordingClient(response)

    assert api_steps.first_presentation_id_or_skip(client, "token-value") == 7


def test_first_presentation_id_or_skip_skips_empty_list():
    client = _RecordingClient(httpx.Response(200, json={"data": []}))

    with pytest.raises(pytest.skip.Exception):
        api_steps.first_presentation_id_or_skip(client, "token-value")


def test_first_presentation_id_or_skip_skips_unavailable_list():
    client = _RecordingClient(httpx.Response(503, text="service unavailable"))

    with pytest.raises(pytest.skip.Exception):
        api_steps.first_presentation_id_or_skip(client, "token-value")


def test_expect_base_response_accepts_success_envelope():
    api_steps.expect_base_response(httpx.Response(200, json={"success": True, "data": {}}))


def test_expect_base_response_accepts_business_refusal_with_reason():
    response = httpx.Response(200, json={"success": False, "error": "team_limit"})

    api_steps.expect_base_response(response)


def test_expect_base_response_requires_success_field():
    with pytest.raises(AssertionError):
        api_steps.expect_base_response(httpx.Response(200, json={"data": {}}))


def test_expect_base_response_requires_reason_on_business_refusal():
    with pytest.raises(AssertionError):
        api_steps.expect_base_response(httpx.Response(200, json={"success": False}))


def test_expect_base_response_reports_unexpected_status():
    with pytest.raises(AssertionError) as error:
        api_steps.expect_base_response(httpx.Response(401, text="unauthorized"))

    assert "401" in str(error.value)


# --- Композитные шаги пробы -------------------------------------------------


@pytest.mark.parametrize(
    ("step", "method"),
    [
        (api_steps.probe_get, "get"),
        (api_steps.probe_post, "post"),
        (api_steps.probe_put, "put"),
        (api_steps.probe_delete, "delete"),
    ],
)
def test_probe_sends_authorized_request_and_checks_status(step, method):
    client = _RecordingClient(httpx.Response(200))

    step(client, "/api/v1/probe", "token-value", (200, 429), json={"a": 1})

    name, args, kwargs = client.calls[0]
    assert name == method
    assert args == ("/api/v1/probe",)
    assert kwargs["headers"] == {"Authorization": "Bearer token-value"}
    if method != "get":
        assert kwargs["json"] == {"a": 1}


def test_probe_reports_unexpected_status():
    client = _RecordingClient(httpx.Response(500))

    with pytest.raises(AssertionError) as error:
        api_steps.probe_get(client, "/api/v1/probe", "token-value", (200,))

    assert "500" in str(error.value)


def test_probe_skips_absent_route():
    client = _RecordingClient(httpx.Response(501))

    with pytest.raises(pytest.skip.Exception):
        api_steps.probe_get(client, "/api/v1/probe", "token-value", (200,))


@pytest.mark.parametrize(
    ("step", "method"),
    [
        (api_steps.unauthorized_probe_get, "get"),
        (api_steps.unauthorized_probe_post, "post"),
        (api_steps.unauthorized_probe_put, "put"),
        (api_steps.unauthorized_probe_delete, "delete"),
    ],
)
def test_unauthorized_probe_does_not_add_authorization(step, method):
    client = _RecordingClient(httpx.Response(401))

    step(client, "/api/v1/probe", (401, 403), json={"a": 1})

    name, args, kwargs = client.calls[0]
    assert name == method
    assert args == ("/api/v1/probe",)
    assert "headers" not in kwargs


def test_unauthorized_probe_reports_unexpected_status():
    client = _RecordingClient(httpx.Response(200))

    with pytest.raises(AssertionError) as error:
        api_steps.unauthorized_probe_get(client, "/api/v1/probe", (401,))

    assert "200" in str(error.value)
