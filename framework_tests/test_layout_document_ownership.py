"""Контракт безопасности UI-фикстуры: шаблон нельзя принять за свою копию."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tests.ui import test_editor_layout_user_flow as flow
from utils.concurrent_runs import OwnedResources


@pytest.mark.parametrize("failure", [False, True])
def test_fixture_cleans_only_created_copy_even_when_preparation_fails(
    monkeypatch, failure,
):
    page = MagicMock()
    cleaned = []
    events = []
    monkeypatch.setattr(flow, "get_presentation_json", lambda *args: {"slides": []})
    monkeypatch.setattr(flow, "_record_document", lambda *args: events.append(args))
    monkeypatch.setattr(flow, "delete_presentation",
                        lambda client, token, pid, **kwargs: cleaned.append(pid))

    resources = OwnedResources("layout-contract")

    def prepare(page, base, client, token, created, resources):
        created.append(20799)
        resources.created("presentation", 20799)
        flow._record_document("created", 20799, "layout-user-flow")
        if failure:
            raise RuntimeError("Ожидание UI прервано после создания")
        return page, 20799, {}, None

    monkeypatch.setattr(flow, "_prepare_layout_document", prepare)
    fixture = flow.layout_document.__wrapped__(
        page, "https://example.com", None, None, resources)
    if failure:
        with pytest.raises(RuntimeError, match="Ожидание UI"):
            next(fixture)
    else:
        assert next(fixture)[1] == 20799
        with pytest.raises(StopIteration):
            next(fixture)
    assert cleaned == [20799]
    with pytest.raises(ValueError, match="чужого объекта"):
        resources.require_owned("presentation", 14732)
    assert events == [("created", 20799, "layout-user-flow"), ("cleaned", 20799)]


def test_preparation_requires_created_id_not_template_url(monkeypatch):
    monkeypatch.setattr(flow, "_record_document", MagicMock())
    page = MagicMock()
    page.url = "https://example.com/edit_pres?presentation_id=14732"
    checked = []
    monkeypatch.setattr(flow, "expect", lambda locator: MagicMock())
    monkeypatch.setattr(flow, "close_templates_panel", lambda page: None)
    page.expect_response.return_value.__enter__.return_value.value.json.return_value = {
        "success": True, "presentation_id": 20799,
    }

    def verify_url(predicate, **kwargs):
        checked.extend([
            predicate("https://example.com/edit_pres?presentation_id=14732"),
            predicate("https://example.com/edit_pres?presentation_id=20799"),
        ])
        raise RuntimeError("Останавливаемся до read-back")

    page.wait_for_url.side_effect = verify_url
    resources = OwnedResources("url-contract")
    with pytest.raises(RuntimeError, match="до read-back"):
        flow._prepare_layout_document(
            page, "https://example.com", None, None, [], resources)
    assert checked == [False, True]
    resources.require_owned("presentation", 20799)
    with pytest.raises(ValueError, match="чужого объекта"):
        resources.require_owned("presentation", 14732)


def test_layout_choice_is_scoped_to_visible_choice_panel():
    from concurrent.futures import ThreadPoolExecutor

    # Другие framework-проверки могут оставлять loop текущего потока активным.
    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(_check_layout_choice_in_browser).result(timeout=30)


def _check_layout_choice_in_browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page()
            page.set_content("""
              <button onclick="document.querySelector('.side_edit_wrapper-example').hidden=false">
                Сменить макет слайда</button>
              <button data-testid="template-item-2" hidden
                onclick="document.title='Неверная миниатюра'">Миниатюра слайда</button>
              <section class="side_edit_wrapper-example" hidden>
                <h2>Выберите новый макет шаблона слайда</h2>
                <button data-testid="template-item-1"
                  onclick="document.title='Первый макет'">Первый</button>
                <button data-testid="template-item-2"
                  onclick="document.title='Второй макет'">Второй</button>
              </section>""")
            flow.choose_layout(page, 2)
            assert page.title() == "Второй макет"
        finally:
            browser.close()
