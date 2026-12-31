"""Вёрстка кнопки «Группировка» в быстром меню.

Oracle: Figma node 13983:109067 и AC1–AC9 карточки 29266.
Проверяется только расположение, состояния и неизменность соседних кнопок;
функциональное поведение группировки проверяется регрессом AC9.
"""
from __future__ import annotations

import allure
import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import delete_presentation, open_editor
from tests.ui.helpers.ui_owned_document import create_ui_document
from tests.ui.test_editor_format_painter_visual import _switch_theme
from tests.ui.test_editor_text_blocks import _create_text_block, _type_and_save_text

pytestmark = [pytest.mark.ui]


def _select_two_texts(page, first_id: int, second_id: int) -> None:
    """Выделить два текстовых объекта рамкой — штатный жест пользователя."""
    board = page.locator('#editorLayer #board[data-cur-board="current"]').bounding_box()
    assert board, "Не удалось измерить board"
    boxes = [
        page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]').bounding_box()
        for item_id in (first_id, second_id)
    ]
    assert all(boxes), f"Не удалось измерить объекты: {boxes}"
    start_x = max(board["x"] + 3, min(b["x"] for b in boxes) - 18)
    start_y = max(board["y"] + 3, min(b["y"] for b in boxes) - 18)
    end_x = min(board["x"] + board["width"] - 3, max(b["x"] + b["width"] for b in boxes) + 8)
    end_y = min(board["y"] + board["height"] - 3, max(b["y"] + b["height"] for b in boxes) + 8)
    page.mouse.move(start_x, start_y)
    page.mouse.down()
    page.mouse.move(end_x, end_y, steps=12)
    page.mouse.up()
    page.wait_for_timeout(1500)


@allure.story("grouping control layout in quick menu")
def test_grouping_button_matches_figma_geometry_and_neighbor_gaps(
    authed_page, ui_base_url, api_client, auth_token
):
    document = create_ui_document(authed_page, ui_base_url, api_client, auth_token)
    try:
        assert authed_page.locator(f'#editorLayer #item_parent[data-id="{document.text_id}"]').bounding_box()
        second_id = _create_text_block(authed_page, "Второй текст", "main")
        authed_page.keyboard.press("Escape")
        authed_page.wait_for_timeout(300)
        _select_two_texts(authed_page, document.text_id, second_id)

        button = authed_page.get_by_role("button", name="Группировка", exact=True)
        expect(button).to_have_count(1)
        box = button.bounding_box()
        assert box is not None
        assert 31 <= box["width"] <= 33, f"button width={box['width']}"
        assert 31 <= box["height"] <= 33, f"button height={box['height']}"

        toolbar = authed_page.locator("[role=toolbar]:visible").last
        buttons = toolbar.locator("button").evaluate_all(
            """nodes => nodes.map(node => {
                const r = node.getBoundingClientRect();
                return {
                    label: node.getAttribute('aria-label') || '',
                    x: r.x, y: r.y, width: r.width, height: r.height
                };
            })"""
        )
        index = next(i for i, item in enumerate(buttons) if item["label"] == "Группировка")
        neighbors = [buttons[index - 1], buttons[index + 1]]
        for neighbor in neighbors:
            gap = abs(neighbor["x"] - (box["x"] + box["width"]))
            assert 3 <= gap <= 8, f"gap to neighboring control={gap}"
    finally:
        delete_presentation(document.client, document.token, document.id, owner='coverage-ui-created', timeout_seconds=180)


@allure.story("grouping control tooltip and keyboard focus")
@pytest.mark.concurrent_safe("owned")
def test_grouping_button_tooltip_and_keyboard_focus(
    authed_page, ui_base_url, api_client, auth_token, qa_owned_resources
):
    document = create_ui_document(authed_page, ui_base_url, api_client, auth_token)
    qa_owned_resources.created("presentation", document.id)
    try:
        assert authed_page.locator(f'#editorLayer #item_parent[data-id="{document.text_id}"]').bounding_box()
        second_id = _create_text_block(authed_page, "Второй текст", "main")
        _type_and_save_text(authed_page, second_id, "Второй объект для группировки")
        authed_page.keyboard.press("Escape")
        authed_page.wait_for_timeout(300)
        expect(authed_page.locator(f'#editorLayer #item_parent[data-id="{second_id}"]')).to_be_visible()
        _select_two_texts(authed_page, document.text_id, second_id)

        button = authed_page.get_by_role("button", name="Группировка", exact=True)
        expect(button).to_have_count(1)
        button.hover()
        expect(authed_page.locator("[role=tooltip]:visible").filter(has_text="Группировка")).to_be_visible()
        button.focus()
        expect(button).to_be_focused()
        expect(authed_page.locator("[role=tooltip]:visible").filter(has_text="Группировка")).to_be_visible()
    finally:
        qa_owned_resources.require_owned("presentation", document.id)
        delete_presentation(document.client, document.token, document.id, owner='coverage-ui-created', timeout_seconds=180)


@allure.story("grouping control active state and neighbor regression")
def test_grouping_button_active_state_leaves_other_controls_unchanged(
    authed_page, ui_base_url, api_client, auth_token
):
    document = create_ui_document(authed_page, ui_base_url, api_client, auth_token)
    try:
        assert authed_page.locator(f'#editorLayer #item_parent[data-id="{document.text_id}"]').bounding_box()
        second_id = _create_text_block(authed_page, "Второй текст", "main")
        authed_page.keyboard.press("Escape")
        authed_page.wait_for_timeout(300)
        _select_two_texts(authed_page, document.text_id, second_id)

        toolbar = authed_page.locator("[role=toolbar]:visible").last
        before = [
            label for label in toolbar.locator("[aria-label]").evaluate_all(
                "nodes => nodes.map(n => n.getAttribute('aria-label'))"
            )
            if label and label not in {"Группировка", "Разгруппировать"}
        ]
        button = authed_page.get_by_role("button", name="Группировка", exact=True)
        button.click()
        expect(authed_page.get_by_role("button", name="Разгруппировать", exact=True)).to_be_visible()
        after = [
            label for label in toolbar.locator("[aria-label]").evaluate_all(
                "nodes => nodes.map(n => n.getAttribute('aria-label'))"
            )
            if label and label not in {"Группировка", "Разгруппировать"}
        ]
        assert before == after, f"neighbor controls changed: {before} -> {after}"
        authed_page.get_by_role("button", name="Разгруппировать", exact=True).click()
        expect(authed_page.get_by_role("button", name="Группировка", exact=True)).to_be_visible()
    finally:
        delete_presentation(document.client, document.token, document.id, owner='coverage-ui-created', timeout_seconds=180)


@allure.story("grouping control layout in themes and after resize")
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_grouping_button_layout_is_stable_in_themes_and_after_resize(
    theme, authed_page, ui_base_url, api_client, auth_token
):
    document = create_ui_document(authed_page, ui_base_url, api_client, auth_token)
    try:
        assert authed_page.locator(f'#editorLayer #item_parent[data-id="{document.text_id}"]').bounding_box()
        second_id = _create_text_block(authed_page, "Второй текст", "main")
        authed_page.keyboard.press("Escape")
        authed_page.wait_for_timeout(300)
        _select_two_texts(authed_page, document.text_id, second_id)
        _switch_theme(authed_page, theme)

        button = authed_page.get_by_role("button", name="Группировка", exact=True)
        expect(button).to_be_visible()
        first_box = button.bounding_box()
        assert first_box is not None
        assert 31 <= first_box["width"] <= 33
        assert 31 <= first_box["height"] <= 33

        authed_page.set_viewport_size({"width": 1100, "height": 800})
        authed_page.wait_for_timeout(1200)
        second_box = button.bounding_box()
        assert second_box is not None
        assert 31 <= second_box["width"] <= 33
        assert 31 <= second_box["height"] <= 33
    finally:
        delete_presentation(document.client, document.token, document.id, owner='coverage-ui-created', timeout_seconds=180)
