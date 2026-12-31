"""Граница переноса: пользовательский заголовок без основного текста."""
import allure
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import get_presentation_json, wait_for_presentation_json
from tests.ui.test_editor_layout_user_flow import choose_layout, layout_document


@pytest.mark.ui
@allure.story("Смена макета с единственным пользовательским заголовком")
def test_title_only_layout_preserves_user_title_after_adaptation(
    layout_document, api_client, auth_token,
):
    """AC1/2: единственный пользовательский заголовок не теряется при адаптации."""
    page, pid, _, board = layout_document
    modifier = "Meta" if page.evaluate("navigator.platform").startswith("Mac") else "Control"
    main = board.locator('[data-text-type="main"][data-lorem-mode="temp_original"]')
    main.dblclick()
    main.locator('[contenteditable="true"]').press(f"{modifier}+A")
    page.keyboard.press("Backspace")
    page.keyboard.press("Escape")
    title = board.locator('[data-text-type="title"]')
    title.dblclick()
    title.locator('[contenteditable="true"]').press(f"{modifier}+A")
    page.keyboard.insert_text("Итоги исследования команды")
    page.keyboard.press("Escape")
    source = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: "Итоги исследования команды" in str(p["slides"])
        and "результаты исследования" not in str(p["slides"]),
        description="Через интерфейс подготовлен только пользовательский заголовок")
    choose_layout(page, 22)
    # Отсутствие AI предусмотрено для title-only → SmartRepeat, но в этом
    # готовом шаблоне SmartRepeat нет. Здесь проверяется обычная адаптация.
    page.get_by_role("button", name="Ок", exact=True).click()
    stop = page.get_by_role("button", name="Остановить генерацию", exact=True)
    expect(stop).to_be_visible(timeout=30000)
    expect(stop).to_be_hidden(timeout=120000)
    expect(board).to_contain_text("Итоги исследования команды")
    visible = board.inner_text()
    page.locator('[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]').click()
    page.wait_for_url("**/dashboard/presentations")
    changed = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: len(p["slides"]) == 1
        and p["slides"][0]["items"] != source["slides"][0]["items"]
        and "Итоги исследования команды" in str(p["slides"]),
        description="Другой макет сохранил единственный заголовок")
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(board).to_have_text(visible, use_inner_text=True, timeout=60000)
    expect(board).to_contain_text("Итоги исследования команды", timeout=60000)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == changed["slides"]
