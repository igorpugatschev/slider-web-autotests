from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from clients import api_client
from utils import ui_runtime


@pytest.mark.parametrize(
    "url",
    (
        "https://slider-ai.ru",
        "https://slider-ai.ru/api/v1/user",
        "https://www.slider-ai.ru/api/v1/user",
    ),
)
def test_is_production_url_accepts_known_production_hosts(url):
    assert api_client.is_production_url(url)


@pytest.mark.parametrize(
    "url",
    (
        "https://staging.example.internal",
        "https://dev.example.internal",
        "https://evil-slider-ai.ru",
        "https://slider-ai.ru.evil.example",
    ),
)
def test_is_production_url_rejects_nonproduction_hosts(url):
    assert not api_client.is_production_url(url)


def test_get_to_production_reaches_transport():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    with api_client.APIClient(
        base_url="https://slider-ai.ru",
        transport=httpx.MockTransport(handler),
    ) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert [request.method for request in requests] == ["GET"]


def test_delete_forwards_json_body_to_transport():
    """DELETE с телом используется удалением пользовательских шрифтов."""
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"success": True})

    with api_client.APIClient(
        base_url="https://staging.example.internal",
        transport=httpx.MockTransport(handler),
    ) as client:
        response = client.delete("/api/v1/fonts/user", json={"ids": [7]})

    assert response.status_code == 200
    assert json.loads(requests[0].content) == {"ids": [7]}
    assert requests[0].headers["content-type"] == "application/json"


@pytest.mark.parametrize("method", ("post", "put", "patch", "delete"))
def test_mutating_request_to_production_is_blocked_before_transport(method):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200)

    with api_client.APIClient(
        base_url="https://slider-ai.ru",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(
            api_client.ProductionMutationBlockedError,
            match="production",
        ):
            getattr(client, method)("/api/v1/user")

    assert requests == []


@pytest.mark.parametrize("method", ("post", "put", "patch", "delete"))
def test_mutating_request_to_stage_reaches_transport(method):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200)

    with api_client.APIClient(
        base_url="https://staging.example.internal",
        transport=httpx.MockTransport(handler),
    ) as client:
        response = getattr(client, method)("/api/v1/user")

    assert response.status_code == 200
    assert [request.method for request in requests] == [method.upper()]


def test_absolute_production_url_is_blocked_from_nonproduction_client():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200)

    with api_client.APIClient(
        base_url="https://staging.example.internal",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(api_client.ProductionMutationBlockedError):
            client.post("https://slider-ai.ru/api/v1/user")

    assert requests == []


def test_post_supports_multipart_data_and_files_on_stage():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(201, json={"ok": True})

    with api_client.APIClient(
        base_url="https://staging.example.internal",
        transport=httpx.MockTransport(handler),
    ) as client:
        response = client.post(
            "/api/v1/library/file",
            data={"folder_id": "42"},
            files={"file": ("fixture.png", b"\x89PNG\r\n", "image/png")},
        )

    body = requests[0].read()
    assert response.status_code == 201
    assert requests[0].headers["content-type"].startswith("multipart/form-data; boundary=")
    assert b'name="folder_id"' in body
    assert b"42" in body
    assert b'filename="fixture.png"' in body
    assert b"image/png" in body


def test_direct_httpx_mutation_is_blocked_before_transport():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200)

    with api_client.APIClient(
        base_url="https://slider-ai.ru",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(api_client.ProductionMutationBlockedError):
            client.client.request("DELETE", "/api/v1/team/member")

    assert requests == []


def test_auth_headers_builds_bearer_header():
    headers = api_client.auth_headers("abc123")

    assert headers == {"Authorization": "Bearer abc123"}


def test_auth_headers_adds_content_type_when_requested():
    headers = api_client.auth_headers("abc123", content_type="application/json")

    assert headers == {
        "Authorization": "Bearer abc123",
        "Content-Type": "application/json",
    }


def test_auth_headers_omits_content_type_by_default():
    headers = api_client.auth_headers("abc123")

    assert "Content-Type" not in headers


@pytest.mark.parametrize("token", ("", None))
def test_auth_headers_rejects_tokenless_request(token):
    with pytest.raises(ValueError, match="непустой токен"):
        api_client.auth_headers(token)


def test_auth_headers_accepts_redacted_secret():
    secret = ui_runtime.RedactedSecret("abc123")

    headers = api_client.auth_headers(secret, content_type="application/json")

    assert headers["Authorization"] == "Bearer abc123"
    assert repr(secret) == "<redacted>"


def test_auth_headers_reach_transport():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    with api_client.APIClient(
        base_url="https://staging.example.internal",
        transport=httpx.MockTransport(handler),
    ) as client:
        response = client.get(
            "/api/v1/user",
            headers=api_client.auth_headers("abc123"),
        )

    assert response.status_code == 200
    assert requests[0].headers["authorization"] == "Bearer abc123"


@pytest.mark.parametrize("method", ("post", "put", "patch", "delete"))
async def test_async_mutating_request_to_production_is_blocked_before_transport(method):
    """AsyncAPIClient сохраняет production-mutation guard до transport."""
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200)

    async with api_client.AsyncAPIClient(
        base_url="https://slider-ai.ru",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(
            api_client.ProductionMutationBlockedError,
            match="production",
        ):
            await getattr(client, method)("/api/v1/user")

    assert requests == []


async def test_async_get_to_production_reaches_transport():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    async with api_client.AsyncAPIClient(
        base_url="https://slider-ai.ru",
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert [request.method for request in requests] == ["GET"]


async def test_async_gather_runs_concurrent_requests():
    """Конкурентные запросы одного AsyncAPIClient выполняются совместно."""
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    async with api_client.AsyncAPIClient(
        base_url="https://staging.example.internal",
        transport=httpx.MockTransport(handler),
    ) as client:
        responses = await asyncio.gather(
            client.get("/api/v1/health"),
            client.get("/api/v1/health/status"),
        )

    assert [response.status_code for response in responses] == [200, 200]
    assert sorted(request.url.path for request in requests) == [
        "/api/v1/health",
        "/api/v1/health/status",
    ]
