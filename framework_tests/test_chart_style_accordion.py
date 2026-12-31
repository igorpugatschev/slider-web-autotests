from unittest.mock import Mock
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

import pytest
from playwright.sync_api import sync_playwright
from tests.ui import test_editor_chart_style_settings as charts

from tests.ui.test_editor_chart_style_settings import _ensure_panel_open, _panel, _toggle_fill_mode


def _verify_accordion(page):
    page.set_content("""
        <button aria-expanded="false" onclick="
            this.setAttribute('aria-expanded', 'true');
            this.setAttribute('aria-controls', ':panel:');
            document.getElementById(':panel:').hidden = false;
        ">Стиль диаграмм</button>
        <div id=":panel:" hidden><button role="tab" onclick="this.setAttribute('aria-selected','true')">Градиент</button></div>
    """)
    _ensure_panel_open(page, "Стиль диаграмм")
    _toggle_fill_mode(page, "Градиент")
    assert _panel(page, "Стиль диаграмм").get_by_role("tab", selected=True).inner_text() == "Градиент"


def test_accordion_uses_visible_name_and_controlled_body():
    def verify_offline():
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                context = browser.new_context(offline=True, service_workers="block")
                _verify_accordion(context.new_page())
            finally:
                browser.close()

    # Helper gate отключает автозагрузку pytest-плагинов. Отдельный поток
    # также не наследует event loop других framework-тестов полного прогона.
    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(verify_offline).result()


def test_chart_login_uses_worker_account_on_each_page(monkeypatch):
    role = SimpleNamespace(email_variable="FIXTURE_EMAIL", password_variable="FIXTURE_PASSWORD")
    monkeypatch.setenv(role.email_variable, "qa@example.invalid")
    monkeypatch.setenv(role.password_variable, "fixture")
    login = Mock()
    monkeypatch.setattr(charts, "login", login)
    for page in (Mock(), Mock()):
        assert charts.chart_user_page.__wrapped__(page, role, "https://example.com", "api") is page
        login.assert_called_with(page, "https://example.com", email="qa@example.invalid", password="fixture")
    assert login.call_count == 2


def test_chart_copy_rejects_lost_chart_before_opening_editor(monkeypatch):
    factory = Mock()
    factory.duplicate.return_value = 123
    monkeypatch.setattr(charts, "get_presentation_json", lambda *_: {"slides": []})
    with pytest.raises(AssertionError):
        charts.chart_copy.__wrapped__((42, {"slides": [{"items": [{"chartData": [1]}]}]}),
                                      factory, "client", "token")


def test_chart_document_uses_authenticated_page_and_cleans_owned_copy(monkeypatch):
    page = Mock()
    create = Mock(return_value="template")
    cleanup = Mock()
    monkeypatch.setattr(charts, "_create_presentation_from_template", create)
    monkeypatch.setattr(charts, "_fork_to_own_presentation", Mock(return_value=123))
    monkeypatch.setattr(charts, "delete_presentation", cleanup)
    for name in ("click_content_tool", "click_first_chart_variant", "place_pending_item_on_board",
                 "_open_style_settings", "_select_chart_section", "_place_chart",
                 "_add_slide_from_available_template", "wait_for_presentation_json"):
        monkeypatch.setattr(charts, name, Mock())
    owned = Mock()
    document = charts.chart_scene.__wrapped__(page, "https://example.com", "client", "token", owned)
    next(document)
    create.assert_called_once_with(page, "https://example.com")
    document.close()
    owned.created.assert_called_once_with("presentation", 123)
    owned.require_owned.assert_called_once_with("presentation", 123)
    cleanup.assert_called_once_with("client", "token", 123)


def test_template_picker_closed_after_creation(monkeypatch):
    page = Mock()
    overlay = Mock()
    page.locator.return_value.first = overlay
    expect = Mock()
    monkeypatch.setattr(charts, "expect", expect)

    charts._close_template_picker_after_creation(page)

    overlay.click.assert_called_once_with(position={"x": 10, "y": 10})
    expect.return_value.to_be_hidden.assert_called_once_with(timeout=charts.SLOW)


def test_template_picker_noop_when_already_closed(monkeypatch):
    page = Mock()
    overlay = Mock()
    page.locator.return_value.first = overlay
    expect = Mock()
    expect.return_value.to_be_visible.side_effect = AssertionError("not visible")
    monkeypatch.setattr(charts, "expect", expect)

    charts._close_template_picker_after_creation(page)

    overlay.click.assert_not_called()


def test_create_presentation_from_template_closes_picker_and_returns_url(monkeypatch):
    page = Mock()
    page.url = "https://example.com/dashboard/edit_pres?presentation_id=123"
    dialog = Mock()
    dialog.aria_snapshot.return_value = "dialog"
    page.get_by_role.return_value = dialog
    monkeypatch.setattr(charts, "expect", Mock())
    monkeypatch.setattr(charts, "_user_click", Mock())

    url = charts._create_presentation_from_template(page, "https://example.com")

    assert url == page.url
    page.goto.assert_called_once_with(
        "https://example.com/dashboard/presentations", wait_until="domcontentloaded")
