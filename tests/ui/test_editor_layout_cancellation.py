"""Отмена выбора и активной адаптации сохраняет пользовательский слайд."""
import allure
import json
from copy import deepcopy
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import get_presentation_json
from tests.ui.test_editor_layout_user_flow import choose_layout, layout_document


@pytest.mark.ui
@pytest.mark.parametrize("cancel_at", ["confirmation", "generation"])
@allure.story("Отмена смены макета без потери исходного содержимого")
def test_layout_cancellation_keeps_source_after_reopen(
    layout_document, api_client, auth_token, cancel_at,
):
    """AC3/4: пользователь может отказаться до и во время адаптации."""
    page, pid, before, board = layout_document
    allure.attach(json.dumps(before["slides"], ensure_ascii=False),
                  "Слайды до отмены", allure.attachment_type.JSON)
    visible = board.inner_text()
    choose_layout(page, 3)
    if cancel_at == "confirmation":
        page.get_by_role("button", name="Отмена", exact=True).click()
        # Отмена подтверждения оставляет каталог открытым.
        page.keyboard.press("Escape")
    else:
        page.get_by_role("button", name="Ок", exact=True).click()
        stop = page.get_by_role("button", name="Остановить генерацию", exact=True)
        expect(stop).to_be_visible(timeout=30000)
        stop.click()
        expect(stop).to_be_hidden(timeout=30000)
    expect(board).to_have_text(visible, use_inner_text=True, timeout=30000)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == before["slides"]
    allure.attach(page.screenshot(), "Исходный слайд после отмены", allure.attachment_type.PNG)
    page.locator(
        '[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]'
    ).click()
    page.wait_for_url("**/dashboard/presentations", timeout=60000)
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(board).to_have_text(visible, use_inner_text=True, timeout=60000)
    reopened = get_presentation_json(api_client, auth_token, pid)["slides"]
    allure.attach(json.dumps(reopened, ensure_ascii=False),
                  "Слайды после отмены и открытия", allure.attachment_type.JSON)
    expected = deepcopy(before["slides"])
    # Пустой текст после открытия сериализуется как пустой Doc вместо [].
    # Разрешено только это точное представление; текст и остальные поля
    # по-прежнему сравниваются целиком.
    for slide, actual_slide in zip(expected, reopened):
        for item, actual_item in zip(slide["items"], actual_slide["items"]):
            if item["type"] == "text" and item["value"] == []:
                empty_doc = {
                    "type": "doc", "attrs": {"textType": item["textType"]}, "content": [],
                }
                if actual_item.get("value") == empty_doc:
                    item["value"] = empty_doc
    assert reopened == expected
    choose_layout(page, 3)
    expect(page.get_by_role("button", name="Ок", exact=True)).to_be_visible()
