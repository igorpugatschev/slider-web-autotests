"""Совместимый макет переносит созданный пользователем текст без AI."""
import allure
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import get_presentation_json, wait_for_presentation_json
from tests.ui.test_editor_layout_user_flow import choose_layout, layout_document


@pytest.mark.ui
@allure.story("Перенос содержимого в совместимый макет")
def test_compatible_layout_preserves_user_text_without_generation(
    layout_document, api_client, auth_token,
):
    """AC1/2: тот же набор содержимого получает другую геометрию без генерации."""
    page, pid, before, board = layout_document
    source = before["slides"][0]
    requests = []
    page.on("request", lambda r: requests.append(r.url) if "/ai/v1/llm" in r.url else None)
    # В готовом шаблоне 22 один текстовый слот и нет контентных image-placeholder.
    # Декоративные изображения шаблона не являются пользовательским содержимым.
    choose_layout(page, 22)
    expect(page.get_by_role("button", name="Ок", exact=True)).to_be_hidden()
    expect(board).to_contain_text("результаты исследования")
    changed = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: len(p["slides"]) == 1
        and p["slides"][0]["items"] != source["items"],
        description="Совместимый макет применён")
    actual = changed["slides"][0]
    assert actual["id"] == source["id"]
    assert not requests, "Совместимый перенос запустил генерацию"
    page.reload()
    expect(board).to_contain_text("результаты исследования", timeout=60000)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == changed["slides"]
