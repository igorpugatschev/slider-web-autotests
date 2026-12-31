"""Контракт шага «вход в систему и открытие презентации в редакторе».

Шаг один на все UI-сценарии: пока вход собирался в каждом файле отдельно,
он расходился по локаторам (CSS `input[name="email"]` в одних файлах,
доступные имена в других) и по таймаутам, а правка формы входа требовала
десяти одинаковых исправлений.
"""

from __future__ import annotations

import pytest

from tests.ui.helpers.editor_entry import (
    DASHBOARD_URL_GLOB,
    EMAIL_LABEL,
    LOGIN_PATH,
    PASSWORD_LABEL,
    SUBMIT_NAME,
    editor_url,
    login,
    open_presentation,
)


class _FakeElement:
    def __init__(self, journal: list, name: str) -> None:
        self.journal = journal
        self.name = name

    def fill(self, value: str) -> None:
        self.journal.append((self.name, "fill", value))

    def click(self) -> None:
        self.journal.append((self.name, "click"))


class _FakePage:
    def __init__(self) -> None:
        self.journal: list = []

    def goto(self, url: str, **kwargs) -> None:
        self.journal.append(("goto", url, kwargs))

    def get_by_role(self, role: str, **kwargs) -> _FakeElement:
        self.journal.append(("get_by_role", role, kwargs))
        return _FakeElement(self.journal, f"role:{role}")

    def get_by_label(self, label: str, **kwargs) -> _FakeElement:
        self.journal.append(("get_by_label", label, kwargs))
        return _FakeElement(self.journal, f"label:{label}")

    def wait_for_url(self, glob: str, **kwargs) -> None:
        self.journal.append(("wait_for_url", glob, kwargs))

    def wait_for_timeout(self, milliseconds: int) -> None:
        self.journal.append(("wait_for_timeout", milliseconds))


@pytest.fixture
def fake_page():
    return _FakePage()


@pytest.fixture
def canonical_open(monkeypatch):
    """Подменить уже существующий шаг открытия редактора, чтобы проверить делегирование."""
    calls: list = []

    def _open(page, url):
        calls.append((page, url))
        return ["500 /api/x"], ["console error"]

    monkeypatch.setattr("tests.ui.helpers.editor_entry.open_editor", _open)
    return calls


def test_login_opens_login_page_with_dashboard_target(fake_page):
    login(fake_page, "https://stage.example.com", email="qa@example", password="secret")

    action, url, kwargs = fake_page.journal[0]
    assert action == "goto"
    assert url == f"https://stage.example.com{LOGIN_PATH}"
    assert url.endswith("/auth/login?target=%2Fdashboard")
    assert kwargs["wait_until"] == "domcontentloaded"


def test_login_fills_fields_by_accessible_names(fake_page):
    login(fake_page, "https://stage.example.com", email="qa@example", password="secret")

    assert ("get_by_role", "textbox", {"name": EMAIL_LABEL, "exact": True}) in fake_page.journal
    assert ("get_by_label", PASSWORD_LABEL, {"exact": True}) in fake_page.journal
    assert ("role:textbox", "fill", "qa@example") in fake_page.journal
    assert ("label:Пароль", "fill", "secret") in fake_page.journal


def test_login_submits_by_button_name_and_waits_for_dashboard(fake_page):
    login(fake_page, "https://stage.example.com", email="qa@example", password="secret")

    assert ("get_by_role", "button", {"name": SUBMIT_NAME, "exact": True}) in fake_page.journal
    assert ("role:button", "click") in fake_page.journal
    assert ("wait_for_url", DASHBOARD_URL_GLOB, {"timeout": 90_000}) in fake_page.journal
    assert DASHBOARD_URL_GLOB == "**/dashboard**"


def test_login_takes_credentials_from_settings_by_default(fake_page, monkeypatch):
    monkeypatch.setattr("tests.ui.helpers.editor_entry.VALID_EMAIL", "env@example")
    monkeypatch.setattr("tests.ui.helpers.editor_entry.VALID_PASSWORD", "env-secret")

    login(fake_page, "https://stage.example.com")

    assert ("role:textbox", "fill", "env@example") in fake_page.journal
    assert ("label:Пароль", "fill", "env-secret") in fake_page.journal


def test_login_rejects_empty_credentials(fake_page):
    with pytest.raises(ValueError, match="учётные данные"):
        login(fake_page, "https://stage.example.com", email="", password="secret")

    assert not fake_page.journal, "страница не должна открываться без учётных данных"


def test_login_passes_custom_timeout(fake_page):
    login(
        fake_page,
        "https://stage.example.com",
        email="qa@example",
        password="secret",
        timeout_ms=15_000,
    )

    assert fake_page.journal[0][2]["timeout"] == 15_000
    assert ("wait_for_url", DASHBOARD_URL_GLOB, {"timeout": 15_000}) in fake_page.journal


def test_editor_url_points_to_editor_with_presentation_id():
    assert (
        editor_url("https://stage.example.com", 4242)
        == "https://stage.example.com/dashboard/edit_pres?presentation_id=4242"
    )


def test_open_presentation_delegates_to_canonical_editor_step(fake_page, canonical_open):
    failures, console = open_presentation(fake_page, "https://stage.example.com", 7)

    assert canonical_open == [(fake_page, "https://stage.example.com/dashboard/edit_pres?presentation_id=7")]
    assert failures == ["500 /api/x"]
    assert console == ["console error"]


def test_open_presentation_pauses_only_when_asked(fake_page, canonical_open):
    open_presentation(fake_page, "https://stage.example.com", 7)
    assert not [entry for entry in fake_page.journal if entry[0] == "wait_for_timeout"]

    open_presentation(fake_page, "https://stage.example.com", 7, settle_ms=3_000)
    assert ("wait_for_timeout", 3_000) in fake_page.journal
