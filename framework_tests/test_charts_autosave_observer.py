"""Контракты observer: только event stubs, без браузера, сети и продуктового QA."""
import asyncio
from types import SimpleNamespace

import pytest

from tests.ui.test_charts_reuse_async import run_async
from utils.charts_autosave_observer import (
    ChartAutosaveObserver, ChartAutosaveRequestFailed, ChartAutosaveTimeout,
)


class Page:
    def __init__(self):
        self.handlers = {}

    def on(self, event, callback):
        self.handlers.setdefault(event, []).append(callback)

    def remove_listener(self, event, callback):
        self.handlers[event].remove(callback)

    def emit(self, event, value):
        for callback in list(self.handlers.get(event, [])):
            callback(value)


class Request:
    def __init__(self, *, own_id=41, value=77, mode="set", method="POST", path="/api/rest_presentation", status=200):
        self.method, self.url = method, path
        self.post_data_json = {"mode": mode, "id_pres": own_id, "api": {"value": value}, "token": "fixture-value"}
        self.status = status

    async def response(self):
        return SimpleNamespace(status=self.status)


def test_headers_do_not_finish_and_receipt_contains_no_payload():
    async def scenario():
        page, request = Page(), Request()
        async with ChartAutosaveObserver(page, 41, lambda api: api["value"] == 77) as observer:
            page.emit("request", request)
            page.emit("response", SimpleNamespace(request=request, status=200))
            waiting = asyncio.create_task(observer.wait(timeout=1))
            await asyncio.sleep(0)
            assert not waiting.done()
            page.emit("requestfinished", request)
            receipt = await waiting
            assert receipt == {"method": "POST", "path": "/api/rest_presentation", "mode": "set", "presentation_id": 41, "status": 200, "response_finished": True, "request_failed": False}
            assert "token" not in str(receipt) and "dummy-secret" not in str(receipt)
        assert all(not listeners for listeners in page.handlers.values())
    run_async(scenario())


@pytest.mark.parametrize("changes", [
    {"own_id": 42}, {"own_id": True}, {"value": 76}, {"mode": "get"},
    {"method": "GET"}, {"path": "/api/slider_web/export"},
])
def test_other_document_or_old_data_never_finishes(changes):
    async def scenario():
        page = Page()
        async with ChartAutosaveObserver(page, 41, lambda api: api["value"] == 77) as observer:
            page.emit("requestfinished", Request(**changes))
            with pytest.raises(ChartAutosaveTimeout):
                await observer.wait(timeout=0.01)
    run_async(scenario())


def test_matches_inflight_request_without_request_event_and_reads_finished_status():
    async def scenario():
        page, request = Page(), Request(status=500)
        async with ChartAutosaveObserver(page, 41, lambda api: api["value"] == 77) as observer:
            page.emit("requestfinished", request)
            receipt = await observer.wait(timeout=1)
            assert receipt["response_finished"] is True
            assert receipt["status"] == 500  # receipt не выдаёт продуктовый PASS
    run_async(scenario())


def test_response_of_another_request_cannot_complete_target():
    async def scenario():
        page, target, old = Page(), Request(), Request(value=76)
        async with ChartAutosaveObserver(page, 41, lambda api: api["value"] == 77) as observer:
            page.emit("request", target)
            page.emit("response", SimpleNamespace(request=old, status=200))
            page.emit("requestfinished", old)
            with pytest.raises(ChartAutosaveTimeout):
                await observer.wait(timeout=0.01)
    run_async(scenario())


def test_transport_failure_is_distinct_and_sanitized():
    async def scenario():
        page, request = Page(), Request()
        request.failure = "sensitive transport URL must not enter receipt"
        async with ChartAutosaveObserver(page, 41, lambda api: api["value"] == 77) as observer:
            page.emit("requestfailed", request)
            with pytest.raises(ChartAutosaveRequestFailed) as error:
                await observer.wait(timeout=1)
            assert error.value.receipt["request_failed"] is True
            assert error.value.receipt["response_finished"] is False
            assert "sensitive" not in str(error.value.receipt)
    run_async(scenario())


def test_timeout_requires_explicit_finite_budget_and_detaches_on_exception():
    async def scenario():
        page = Page()
        with pytest.raises(ChartAutosaveTimeout):
            async with ChartAutosaveObserver(page, 41, lambda api: True) as observer:
                for budget in [0, -1, float("inf"), float("nan"), True]:
                    with pytest.raises(ValueError):
                        await observer.wait(timeout=budget)
                await observer.wait(timeout=0.01)
        assert all(not listeners for listeners in page.handlers.values())
    run_async(scenario())


def test_response_lookup_is_also_bounded_and_observer_is_one_shot():
    class SlowRequest(Request):
        async def response(self):
            await asyncio.Event().wait()

    async def scenario():
        page, request = Page(), SlowRequest()
        observer = ChartAutosaveObserver(page, 41, lambda api: api["value"] == 77)
        async with observer:
            page.emit("requestfinished", request)
            with pytest.raises(ChartAutosaveTimeout):
                await observer.wait(timeout=0.01)
        with pytest.raises(RuntimeError):
            async with observer:
                pass
    run_async(scenario())


@pytest.mark.parametrize("headers", [False, True])
def test_timeout_receipt_distinguishes_unseen_and_pending_target(headers):
    async def scenario():
        page, request = Page(), Request()
        async with ChartAutosaveObserver(page, 41, lambda api: api["value"] == 77) as observer:
            if headers:
                page.emit("response", SimpleNamespace(request=request, status=200))
            with pytest.raises(ChartAutosaveTimeout) as error:
                await observer.wait(timeout=0.01)
            assert error.value.receipt == {
                "presentation_id": 41, "target_seen": headers,
                "headers_received": headers, "status": 200 if headers else None,
            }
    run_async(scenario())


def test_unexpected_request_parser_error_is_not_swallowed():
    class BrokenRequest(Request):
        @property
        def post_data_json(self):
            raise RuntimeError("unexpected parser failure")

        @post_data_json.setter
        def post_data_json(self, value):
            pass

    async def scenario():
        page = Page()
        async with ChartAutosaveObserver(page, 41, lambda api: True):
            with pytest.raises(RuntimeError, match="unexpected parser failure"):
                page.emit("request", BrokenRequest())
    run_async(scenario())
