"""Юнит-тесты сценариев UI MCP smoke-раннера.

Проверяют намерение, а не только поведение:
- ожидание редактора щедрое по умолчанию: тяжёлая презентация может
  готовиться долго, фиксированного SLA нет;
- отсутствие preview-скриншотов у неотрендеренных презентаций — ожидаемое
  поведение и не роняет сценарий;
- dispatch каталога полон: каждый id из smoke_cases.json реализован.
"""

from __future__ import annotations

import pytest

from scripts.ui_mcp_runner import (
    EDITOR_READY_WAIT_MS,
    EDITOR_URL_WAIT_MS,
    _collect_runtime_signals,
    _editor_open_case,
    _is_benign_preview_error,
    _public_landing_case,
    _run_case,
)

BASE_URL = "https://staging.example.internal"


class _Locator:
    def __init__(self, *, visible: bool = True, fail_hidden_wait: bool = False):
        self.visible = visible
        self.fail_hidden_wait = fail_hidden_wait
        self.wait_calls: list[tuple[str, int | None]] = []
        self.clicks = 0

    @property
    def first(self) -> "_Locator":
        return self

    def is_visible(self, timeout: int | None = None) -> bool:
        return self.visible

    def wait_for(self, state: str, timeout: int | None = None) -> None:
        self.wait_calls.append((state, timeout))
        if state == "hidden" and self.fail_hidden_wait:
            raise TimeoutError("spinner не скрылся")

    def click(self) -> None:
        self.clicks += 1

    def count(self) -> int:
        return 1 if self.visible else 0

    def locator(self, _selector: str) -> "_Locator":
        return _Locator(visible=True)

    def fill(self, _value: str) -> None:
        return None


class _Response:
    def __init__(self, status: int, url: str = f"{BASE_URL}/"):
        self.status = status
        self.url = url


class _Message:
    def __init__(self, type_: str, text: str, location: dict | None = None):
        self.type = type_
        self.text = text
        self.location = location or {}


class _Page:
    def __init__(
        self,
        *,
        status: int | None = 200,
        hero_visible: bool = True,
        card_visible: bool = True,
        editor_visible: bool = True,
        spinner_visible: bool = False,
        spinner_stuck: bool = False,
        url: str = f"{BASE_URL}/dashboard/edit_pres?presentation_id=1",
    ):
        self._status = status
        self._url = url
        self.selectors = {
            "h1": _Locator(visible=hero_visible),
            "a[href*='/dashboard/edit_pres']": _Locator(visible=card_visible),
            "[class*='editor']": _Locator(visible=editor_visible),
            "[class*='spinner']": _Locator(
                visible=spinner_visible, fail_hidden_wait=spinner_stuck
            ),
        }
        self.handlers: dict[str, list] = {}
        self.url_timeouts: list[int | None] = []
        self.goto_urls: list[str] = []

    def goto(self, url: str) -> _Response | None:
        self.goto_urls.append(url)
        if self._status is None:
            return None
        return _Response(self._status)

    def wait_for_load_state(self, _state: str, timeout: int | None = None) -> None:
        return None

    def wait_for_url(self, predicate, timeout: int | None = None) -> None:
        self.url_timeouts.append(timeout)
        if not predicate(self._url):
            raise TimeoutError("url не достигнут")

    def locator(self, selector: str) -> _Locator:
        return self.selectors.get(selector) or _Locator(visible=True)

    def on(self, event: str, handler) -> None:
        self.handlers.setdefault(event, []).append(handler)

    def emit_console(self, message: _Message) -> None:
        for handler in self.handlers.get("console", []):
            handler(message)

    def emit_response(self, response: _Response) -> None:
        for handler in self.handlers.get("response", []):
            handler(response)


def test_public_landing_passes_on_200_with_visible_hero() -> None:
    page = _Page(status=200, hero_visible=True)
    _public_landing_case(page, BASE_URL)
    assert page.goto_urls == [BASE_URL]


def test_public_landing_fails_on_http_error_status() -> None:
    with pytest.raises(RuntimeError, match="503"):
        _public_landing_case(_Page(status=503), BASE_URL)


def test_public_landing_fails_without_response() -> None:
    with pytest.raises(RuntimeError, match="нет ответа"):
        _public_landing_case(_Page(status=None), BASE_URL)


def test_public_landing_fails_when_hero_missing() -> None:
    with pytest.raises(RuntimeError, match="hero-заголовок"):
        _public_landing_case(_Page(status=200, hero_visible=False), BASE_URL)


def test_editor_open_uses_generous_waits_and_waits_spinner_hidden() -> None:
    page = _Page(spinner_visible=True)
    _editor_open_case(page, BASE_URL)
    assert page.url_timeouts == [EDITOR_URL_WAIT_MS]
    editor = page.selectors["[class*='editor']"]
    assert ("visible", EDITOR_READY_WAIT_MS) in editor.wait_calls
    spinner = page.selectors["[class*='spinner']"]
    assert ("hidden", EDITOR_READY_WAIT_MS) in spinner.wait_calls


def test_editor_open_tolerates_stuck_spinner_wait() -> None:
    page = _Page(spinner_visible=True, spinner_stuck=True)
    _editor_open_case(page, BASE_URL)


def test_editor_open_fails_when_presentation_card_missing() -> None:
    with pytest.raises(RuntimeError, match="карточка"):
        _editor_open_case(_Page(card_visible=False), BASE_URL)


def test_editor_open_default_waits_are_not_tight() -> None:
    # Пользовательское правило: навигация быстрая, готовность содержимого
    # не ограничена жёстким SLA — лимиты по умолчанию щедрые.
    assert EDITOR_URL_WAIT_MS >= 30000
    assert EDITOR_READY_WAIT_MS >= 120000


def test_run_case_dispatches_every_catalog_case() -> None:
    for case_id in (
        "public_landing_runtime",
        "auth_login",
        "dashboard_load",
        "editor_open_first_presentation",
    ):
        _run_case(_Page(), case_id, BASE_URL, "user@example.com", "secret")


def test_run_case_rejects_unknown_case_id() -> None:
    with pytest.raises(RuntimeError, match="неизвестный id сценария"):
        _run_case(_Page(), "no_such_case", BASE_URL, "user@example.com", "secret")


def test_benign_preview_error_matrix() -> None:
    assert _is_benign_preview_error(
        "Presentation not screenshots or presentation not user", {}
    )
    assert _is_benign_preview_error(
        "Failed to load resource: the server responded with a status of 404 ()",
        {"url": f"{BASE_URL}/static/cloud/library/1/9358.png"},
    )
    assert not _is_benign_preview_error(
        "Failed to load resource: the server responded with a status of 404 ()",
        {"url": f"{BASE_URL}/static/js/app.js"},
    )
    assert not _is_benign_preview_error("Uncaught TypeError: boom", {})


def test_runtime_signals_drop_benign_preview_and_keep_real_errors() -> None:
    page = _Page()
    console_errors, network_5xx = _collect_runtime_signals(page)
    page.emit_console(
        _Message(
            "error",
            "Presentation not screenshots or presentation not user",
        )
    )
    page.emit_console(
        _Message(
            "error",
            "Failed to load resource: the server responded with a status of 404 ()",
            {"url": f"{BASE_URL}/static/cloud/library/1/9358.png"},
        )
    )
    page.emit_console(_Message("warning", "deprecation notice"))
    page.emit_console(_Message("error", "Uncaught TypeError: boom"))
    page.emit_response(_Response(502, f"{BASE_URL}/api/rest_presentation"))
    page.emit_response(_Response(200, f"{BASE_URL}/api/rest_presentation"))
    assert console_errors == ["Uncaught TypeError: boom"]
    assert network_5xx == [f"502 {BASE_URL}/api/rest_presentation"]
