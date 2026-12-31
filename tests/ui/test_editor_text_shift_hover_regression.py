"""Постоянная регрессия 29166: Shift+hover не должен подсвечивать текст жёлтым.

Используется пользовательский жест: зажатый Shift и наведение мышью на текст
в редакторе. Oracle — публичный DOM-атрибут и вычисленный pointer-events, а не
цвет пикселей (в исходниках жёлтой подсветки нет).
"""

from __future__ import annotations

import os

import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import open_editor
from tests.ui.helpers.editor_entry import open_presentation

pytestmark = pytest.mark.ui

SLOW = 60_000
TEXT_OBJECT = '#editorLayer #item_parent[data-type="text"]'
TEXT_HOST = "#editorLayer [data-text-id][data-text-type]"
NON_TEXT_OBJECT = '#editorLayer #item_parent[data-type]:not([data-type="text"])'
SHIELD = "#editorLayer [data-shift-hover-disabled]"


@pytest.fixture
def shift_hover_page(browser, browser_context_args, auth_storage_state, ui_base_url):
    context = browser.new_context(**browser_context_args, storage_state=auth_storage_state)
    page = context.new_page()
    presentation_id = int(os.environ.get("UI_PRESENTATION_ID", "3739"))
    open_presentation(page, ui_base_url, presentation_id)
    page.locator(TEXT_OBJECT).first.wait_for(state="visible", timeout=SLOW)
    try:
        yield page
    finally:
        context.close()


def _hover_center(page, locator) -> None:
    locator.wait_for(state="visible", timeout=SLOW)
    box = locator.bounding_box()
    assert box and box["width"] > 0 and box["height"] > 0
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def test_shift_hover_disables_text_hit_testing(shift_hover_page):
    """Позитив: Shift+hover по тексту ставит защиту и снимает hit-testing."""
    page = shift_hover_page
    text_object = page.locator(TEXT_OBJECT).first
    page.keyboard.down("Shift")
    try:
        _hover_center(page, text_object)
        shield = page.locator(SHIELD)
        expect(shield.first).to_have_count(1)
        pointer_events = shield.first.evaluate(
            "el => window.getComputedStyle(el).pointerEvents"
        )
        assert pointer_events == "none"
    finally:
        page.keyboard.up("Shift")


def test_hover_without_shift_keeps_text_editable(shift_hover_page):
    """Негатив: без Shift защита не появляется и текст остаётся редактируемым."""
    page = shift_hover_page
    text_object = page.locator(TEXT_OBJECT).first
    _hover_center(page, text_object)
    expect(page.locator(SHIELD)).to_have_count(0)

    text_id = page.locator(TEXT_HOST).first.get_attribute("data-text-id")
    assert text_id
    page.mouse.click(*_center(text_object))
    editor = page.locator(f'#editorLayer [role="textbox"][data-text-id="{text_id}"]')
    expect(editor).to_be_visible()


def test_shift_hover_does_not_affect_non_text_object(shift_hover_page):
    """Граница области значения: защита ставится на текст, не на нетекстовый объект."""
    page = shift_hover_page
    other = page.locator(NON_TEXT_OBJECT).first
    other.wait_for(state="visible", timeout=SLOW)
    page.keyboard.down("Shift")
    try:
        _hover_center(page, other)
        # Продукт ставит атрибут на все текстовые контейнеры при зажатом Shift,
        # но сам нетекстовый объект не получает защиту и остаётся доступным.
        assert other.get_attribute("data-shift-hover-disabled") is None
        assert page.locator(SHIELD).count() > 0, "текстовые контейнеры должны быть защищены при Shift"
    finally:
        page.keyboard.up("Shift")


def _center(locator) -> tuple[float, float]:
    box = locator.bounding_box()
    assert box
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
