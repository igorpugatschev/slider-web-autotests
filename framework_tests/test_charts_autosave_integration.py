"""Opt-in синхронизация save_reopen: локальные события, без браузера и сети."""
import asyncio
from types import SimpleNamespace

import pytest

from tests.ui import charts_reuse_async as helpers
from tests.ui.test_charts_reuse_async import run_async


URL = "/dashboard/edit_pres?presentation_id=41"


class Page:
    def __init__(self, calls, on_click=None):
        self.handlers, self.calls, self.on_click = {}, calls, on_click
        self.clicked = asyncio.Event()

    def on(self, event, callback):
        self.handlers.setdefault(event, []).append(callback)

    def remove_listener(self, event, callback):
        self.handlers[event].remove(callback)

    def emit(self, event, value):
        for callback in list(self.handlers.get(event, [])):
            callback(value)

    def locator(self, selector):
        assert selector == "#editorLayer"
        return self

    async def click(self, **kwargs):
        self.calls.append("click")
        if self.on_click:
            self.on_click()
        self.clicked.set()


def setup(monkeypatch, value=0):
    calls, state = [], {"value": value}

    async def read():
        calls.append("read")
        return dict(state)

    async def persisted(read_snapshot, predicate, timeout=30):
        calls.append("persisted")
        assert timeout == 30  # Прежний API-критерий и бюджет не увеличиваются.
        snapshot = await read_snapshot()
        assert predicate(snapshot)
        return snapshot

    async def open_editor(page, url):
        assert url == URL
        calls.append("reopen")

    monkeypatch.setattr(helpers, "persisted", persisted)
    monkeypatch.setattr(helpers, "open_editor", open_editor)
    return calls, state, read


def request(own_id=41):
    return SimpleNamespace(
        method="POST", url="/api/rest_presentation",
        post_data_json={"mode": "set", "id_pres": own_id, "api": {"value": 77}},
    )


def test_default_path_keeps_original_sequence_without_observer(monkeypatch):
    async def scenario():
        calls, state, read = setup(monkeypatch, value=77)
        page = Page(calls)
        result = await helpers.save_reopen(page, URL, read, lambda api: api["value"] == 77)
        assert result == {"value": 77}
        assert calls == ["click", "persisted", "read", "reopen"]
        assert not page.handlers
    run_async(scenario())


def test_optin_waits_for_own_target_finished_then_strict_api_and_reopen(monkeypatch):
    async def scenario():
        calls, state, read = setup(monkeypatch)
        page, target, foreign = Page(calls), request(), request(42)

        def click():
            page.emit("response", SimpleNamespace(request=foreign, status=200))
            page.emit("requestfinished", foreign)
            page.emit("response", SimpleNamespace(request=target, status=200))

        page.on_click = click
        running = asyncio.create_task(helpers.save_reopen(
            page, URL, read, lambda api: api["value"] == 77,
            observe_target_save=True, autosave_timeout=1,
        ))
        await page.clicked.wait()
        await asyncio.sleep(0)
        assert not running.done()  # Заголовки HTTP 200 ещё не завершённый ответ.
        assert calls == ["read", "click"]
        state["value"] = 77
        page.emit("requestfinished", target)
        result = await running
        assert result == {"value": 77}
        assert calls == ["read", "click", "persisted", "read", "reopen"]
        assert all(not listeners for listeners in page.handlers.values())
    run_async(scenario())


def test_optin_noop_reopens_existing_api_result_without_new_save(monkeypatch):
    async def scenario():
        calls, state, read = setup(monkeypatch, value=77)
        page = Page(calls)
        result = await helpers.save_reopen(
            page, URL, read, lambda api: api["value"] == 77,
            observe_target_save=True,
        )
        assert result == {"value": 77}
        assert calls == ["read", "reopen"]
        assert not page.handlers
    run_async(scenario())


def test_optin_rejects_http_error_and_detaches_without_reopening(monkeypatch):
    async def scenario():
        calls, state, read = setup(monkeypatch)
        page, target = Page(calls), request()

        def click():
            page.emit("response", SimpleNamespace(request=target, status=500))
            page.emit("requestfinished", target)

        page.on_click = click
        with pytest.raises(AssertionError, match="HTTP 200"):
            await helpers.save_reopen(
                page, URL, read, lambda api: api["value"] == 77,
                observe_target_save=True, autosave_timeout=1,
            )
        assert calls == ["read", "click"]
        assert all(not listeners for listeners in page.handlers.values())
    run_async(scenario())


@pytest.mark.parametrize("url", [
    "/dashboard/edit_pres", "/dashboard/edit_pres?presentation_id=0",
    "/dashboard/edit_pres?presentation_id=41&presentation_id=42",
])
def test_optin_rejects_missing_or_ambiguous_own_document(monkeypatch, url):
    async def scenario():
        calls, state, read = setup(monkeypatch)
        with pytest.raises(ValueError, match="ID"):
            await helpers.save_reopen(Page(calls), url, read, lambda api: True, observe_target_save=True)
        assert not calls
    run_async(scenario())
