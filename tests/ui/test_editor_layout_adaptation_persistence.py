"""Сохранение завершённой адаптации независимо от истории Undo/Redo."""
import allure
import pytest
import re
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import get_presentation_json, wait_for_presentation_json
from tests.ui.test_editor_layout_user_flow import choose_layout, layout_document


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
@allure.story("Сохранение завершённой адаптации макета")
def test_completed_layout_adaptation_survives_dashboard_reopen(
    layout_document, api_client, auth_token,
):
    """AC1/2: штатный выход сохраняет новый макет и пользовательский смысл."""
    page, pid, before, board = layout_document
    choose_layout(page, 3)
    page.get_by_role("button", name="Ок", exact=True).click()
    stop = page.get_by_role("button", name="Остановить генерацию", exact=True)
    expect(stop).to_be_visible(timeout=30000)
    expect(stop).to_be_hidden(timeout=120000)
    expect(board).to_contain_text("результаты исследования", timeout=30000)
    expect(page.get_by_text("Не удалось сменить макет", exact=True)).to_be_hidden()
    visible = board.inner_text()
    allure.attach(page.screenshot(), "Завершённая адаптация", allure.attachment_type.PNG)
    page.locator(
        '[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]'
    ).click()
    page.wait_for_url("**/dashboard/presentations")
    saved = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: len(p["slides"]) == 1
        and p["slides"][0]["items"] != before["slides"][0]["items"],
        description="Штатный выход сохранил изменённые объекты")
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(board).to_have_text(visible, use_inner_text=True, timeout=60000)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == saved["slides"]


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
@allure.story("Адаптация нескольких пользовательских текстовых блоков")
def test_layout_adapts_multiple_text_blocks_and_ignores_empty_block(
    layout_document, api_client, auth_token,
):
    """AC2: адаптация сохраняет сведения из обоих непустых блоков."""
    from tests.ui.test_editor_text_blocks import _create_text_block, _type_and_save_text

    page, pid, _, board = layout_document
    page.keyboard.press("Escape")
    text_id = _create_text_block(page, "Дополнительный основной текст", "main")
    _type_and_save_text(
        page, text_id, "Второе наблюдение: архив хранит протокол испытаний.")
    _create_text_block(page, "Пустой основной текст", "main")
    page.keyboard.press("Escape")
    wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: "протокол испытаний" in str(p["slides"]),
        description="Дополнительный текст сохранён до адаптации")
    choose_layout(page, 3)
    page.get_by_role("button", name="Ок", exact=True).click()
    stop = page.get_by_role("button", name="Остановить генерацию", exact=True)
    expect(stop).to_be_visible(timeout=30000)
    expect(stop).to_be_hidden(timeout=120000)
    expect(board).to_contain_text(re.compile("исследован", re.I))
    expect(board).to_contain_text(re.compile("архив", re.I))
    expect(board).to_contain_text(re.compile("протокол", re.I))
    visible = board.inner_text()
    page.locator(
        '[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]'
    ).click()
    page.wait_for_url("**/dashboard/presentations")
    saved = get_presentation_json(api_client, auth_token, pid)
    assert len(saved["slides"]) == 1
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(board).to_have_text(visible, use_inner_text=True, timeout=60000)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == saved["slides"]
