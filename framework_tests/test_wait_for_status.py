# framework_tests/test_wait_for_status.py
"""Unit-контракт polling-статуса PPTX-конвертации (utils/wait_for_status.py)."""
import httpx
import pytest

from utils import wait_for_status
from utils.wait_for_status import (
    _classify_poll_response,
    wait_for_conversion_complete_async,
)


def _status_body(status: str) -> dict:
    data = {"status": status}
    if status == "done":
        data["content"] = {"slides": [{"items": []}]}
    return {"success": True, "data": data, "meta": {}}


def _response(status_code: int, json_body: dict | None = None) -> httpx.Response:
    return httpx.Response(status_code, json=json_body or {})


def _make_async_client(responses: list[httpx.Response], calls: list) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return responses.pop(0)

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://staging.example.internal"
    )


# ─── _classify_poll_response ──────────────────────────────────────────────────


def test_classify_done_returns_data():
    finished, data = _classify_poll_response(_response(200, _status_body("done")))
    assert finished is True
    assert data is not None
    assert data.status == "done"


def test_classify_failed_finishes_without_data():
    finished, data = _classify_poll_response(_response(200, _status_body("failed")))
    assert finished is True
    assert data is None


@pytest.mark.parametrize("status", ["pending", "processing", "not-found", "outdated"])
def test_classify_pending_continues_polling(status):
    finished, data = _classify_poll_response(_response(200, _status_body(status)))
    assert finished is False
    assert data is None


def test_classify_not_found_continues_polling():
    finished, data = _classify_poll_response(_response(404))
    assert finished is False
    assert data is None


def test_classify_rate_limit_raises_when_not_skipping(monkeypatch):
    monkeypatch.setattr(wait_for_status, "SKIP_ON_RATE_LIMIT", False)
    with pytest.raises(AssertionError, match="Rate limit"):
        _classify_poll_response(_response(429))


def test_classify_rate_limit_skips(monkeypatch):
    monkeypatch.setattr(wait_for_status, "SKIP_ON_RATE_LIMIT", True)
    with pytest.raises(pytest.skip.Exception, match="429"):
        _classify_poll_response(_response(429))


# ─── wait_for_conversion_complete_async ───────────────────────────────────────


async def test_wait_async_returns_done_payload():
    calls: list = []
    async with _make_async_client([_response(200, _status_body("done"))], calls) as client:
        data = await wait_for_conversion_complete_async(
            client, {"Authorization": "Bearer token"}, "uid-1", max_retries=1, delay=0
        )
    assert data is not None
    assert data.status == "done"
    assert len(calls) == 1


async def test_wait_async_retries_until_done():
    calls: list = []
    async with _make_async_client(
        [_response(404), _response(200, _status_body("done"))], calls
    ) as client:
        data = await wait_for_conversion_complete_async(
            client, {"Authorization": "Bearer token"}, "uid-1", max_retries=2, delay=0
        )
    assert data is not None
    assert len(calls) == 2


async def test_wait_async_failed_conversion_returns_none():
    calls: list = []
    async with _make_async_client([_response(200, _status_body("failed"))], calls) as client:
        data = await wait_for_conversion_complete_async(
            client, {"Authorization": "Bearer token"}, "uid-1", max_retries=1, delay=0
        )
    assert data is None


async def test_wait_async_exhausted_retries_returns_none(capsys):
    calls: list = []
    async with _make_async_client([_response(404), _response(404)], calls) as client:
        data = await wait_for_conversion_complete_async(
            client, {"Authorization": "Bearer token"}, "uid-1", max_retries=2, delay=0
        )
    assert data is None
    assert len(calls) == 2
    assert "не завершена" in capsys.readouterr().out


async def test_wait_async_timeout_skips_by_policy(monkeypatch):
    monkeypatch.setattr(wait_for_status, "SKIP_ON_TIMEOUT", True)
    calls: list = []

    def raise_timeout(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ConnectTimeout("poll timeout", request=request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(raise_timeout), base_url="https://staging.example.internal"
    ) as client:
        with pytest.raises(pytest.skip.Exception, match="Timeout"):
            await wait_for_conversion_complete_async(
                client, {"Authorization": "Bearer token"}, "uid-1", max_retries=1, delay=0
            )


async def test_wait_async_timeout_reraises_when_not_skipping(monkeypatch):
    monkeypatch.setattr(wait_for_status, "SKIP_ON_TIMEOUT", False)

    def raise_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("poll timeout", request=request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(raise_timeout), base_url="https://staging.example.internal"
    ) as client:
        with pytest.raises(httpx.TimeoutException):
            await wait_for_conversion_complete_async(
                client, {"Authorization": "Bearer token"}, "uid-1", max_retries=1, delay=0
            )
