"""Открытие заранее подготовленной UI-презентации не меняет её данные."""
import os

import allure
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import get_presentation_json


@pytest.mark.ui
@allure.story("Открытие существующей презентации без изменения макетов")
def test_existing_presentation_layout_is_read_only_on_open(
    authed_page, ui_base_url, api_client, auth_token,
):
    """AC10: сравнение с независимым снимком до открытия, без редактирования."""
    pid = os.environ.get("UI_EXISTING_PRESENTATION_ID")
    assert pid and pid.isdecimal(), "Нужен ID существующей UI-презентации для read-only проверки"
    before = get_presentation_json(api_client, auth_token, int(pid))
    assert before["slides"], "Read-only фикстура должна содержать слайды"
    page = authed_page
    page.goto(f"{ui_base_url}/dashboard/presentations")
    page.locator(f'a[href*="presentation_id={pid}"]').click()
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=60000)
    thumbnails = page.locator('#list [data-order]')
    expect(thumbnails).to_have_count(len(before["slides"]))
    board = page.locator('#editorLayer #board[data-cur-board="current"]')
    for index, slide in enumerate(before["slides"]):
        thumbnails.nth(index).click()
        expect(board.locator('[id="item_parent"]')).to_have_count(len(slide["items"]))
    page.locator(
        '[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]'
    ).click()
    page.wait_for_url("**/dashboard/presentations", timeout=60000)
    assert get_presentation_json(api_client, auth_token, int(pid))["slides"] == before["slides"]
