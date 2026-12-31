"""Текущий макет распознаётся после обычного повторного открытия."""
import allure
import json
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import get_presentation_json
from tests.ui.test_editor_layout_user_flow import choose_layout, layout_document


@pytest.mark.ui
@pytest.mark.concurrent_safe("owned")
@allure.story("Идентичность макета после сохранения и открытия")
def test_current_layout_after_reopen_does_not_generate_or_change_content(
    layout_document, api_client, auth_token,
):
    """AC5/10: открытие не теряет идентичность и не меняет сохранённые объекты."""
    page, pid, before, board = layout_document
    page.reload()
    expect(board).to_contain_text("результаты исследования", timeout=60000)
    reopened = get_presentation_json(api_client, auth_token, pid)
    allure.attach(json.dumps({"before": before["slides"], "reopened": reopened["slides"]},
                             ensure_ascii=False), "Данные до выбора текущего макета",
                  allure.attachment_type.JSON)
    assert reopened["slides"] == before["slides"]
    visible = board.inner_text()
    generation_requests = []
    page.on("request", lambda r: generation_requests.append(r.url)
            if "/ai/v1/llm" in r.url else None)
    choose_layout(page, 1)
    expect(page.get_by_text("Этот макет уже выбран", exact=True)).to_be_visible()
    expect(board).to_have_text(visible, use_inner_text=True)
    after = get_presentation_json(api_client, auth_token, pid)
    allure.attach(json.dumps({"before": before["slides"], "after": after["slides"]},
                             ensure_ascii=False), "Данные после выбора текущего макета",
                  allure.attachment_type.JSON)
    assert after["slides"] == before["slides"]
    assert not generation_requests
