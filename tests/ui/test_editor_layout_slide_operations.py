"""Смежные пользовательские операции со слайдами после исправления макетов."""
import allure
import json
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import (
    get_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.test_editor_layout_user_flow import layout_document
from tests.ui.helpers.layout_content import layout_content


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
@allure.story("Добавление, копирование, порядок и удаление слайдов")
def test_slide_operations_preserve_layout_content_and_order(
    authed_runtime_intelligence, layout_document, api_client, auth_token,
):
    """AC8/9/10: операции сохраняют содержимое; открытие не меняет документ."""
    page, pid, before, board = layout_document
    original = before["slides"][0]
    page.get_by_role("button", name="Добавить слайд", exact=True).click()
    page.locator("#guide-templates").get_by_test_id("template-item-1").click()
    added = wait_for_presentation_json(
        page, api_client, auth_token, pid, lambda p: len(p["slides"]) == 2,
        description="Слайд с макетом добавлен")
    allure.attach(json.dumps(original, ensure_ascii=False),
                  "Исходный слайд до добавления соседа", allure.attachment_type.JSON)
    allure.attach(json.dumps(added["slides"][0], ensure_ascii=False),
                  "Исходный слайд после добавления соседа", allure.attachment_type.JSON)
    assert layout_content(added["slides"][0]) == layout_content(original)
    assert added["slides"][1]["items"], "Добавлен пустой слайд вместо макета"
    thumbnails = page.locator("#list [data-order]")
    expect(thumbnails).to_have_count(2)
    thumbnails.nth(1).click(button="right")
    page.get_by_text("Дублировать", exact=True).click()
    duplicated = wait_for_presentation_json(
        page, api_client, auth_token, pid, lambda p: len(p["slides"]) == 3,
        description="Дублирование добавило только один слайд")
    assert len({slide["id"] for slide in duplicated["slides"]}) == 3
    # ID объектов у копии новые, но пользовательские тексты должны совпадать.
    expect(thumbnails).to_have_count(3)
    thumbnails.nth(1).click()
    source_text = board.inner_text()
    thumbnails.nth(2).click()
    expect(board).to_have_text(source_text, use_inner_text=True)
    thumbnails.nth(2).click(button="right")
    page.get_by_text("Переместить вверх", exact=True).click()
    reordered = [slide["id"] for slide in duplicated["slides"]]
    reordered[1], reordered[2] = reordered[2], reordered[1]
    wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: [slide["id"] for slide in p["slides"]] == reordered,
        description="Перемещение изменило порядок, не число слайдов")
    thumbnails.nth(1).click(button="right")
    page.get_by_text("Удалить слайд", exact=True).click()
    saved = wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda p: [slide["id"] for slide in p["slides"]]
        == [original["id"], duplicated["slides"][1]["id"]],
        description="Удалена только перемещённая копия")
    assert layout_content(saved["slides"][0]) == layout_content(original)
    page.reload()
    expect(thumbnails).to_have_count(2, timeout=60000)
    assert get_presentation_json(api_client, auth_token, pid)["slides"] == saved["slides"]
