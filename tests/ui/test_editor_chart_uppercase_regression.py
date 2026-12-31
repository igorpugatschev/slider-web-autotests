"""Постоянная регрессия 29060: верхний регистр меток диаграммы.

Проверки построены на пользовательских действиях в редакторе и read-back
сохранённого JSON. Figma-visual остаётся отдельной ручной проверкой oracle.
"""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import (
    click_content_tool,
    click_first_chart_variant,
    delete_presentation,
    place_pending_item_on_board,
    wait_for_presentation_json,
)
from tests.ui.helpers.editor_entry import open_presentation

pytestmark = pytest.mark.ui

SLOW = 60_000
LOCAL_TOGGLE = (
    'div[title="Верхний регистр"] button[aria-pressed][aria-label="Uppercase toggle"]'
)
SIDE_PANELS = (
    "Диаграмма",
    "Итоговые метки",
    "Положительные",
    "Отрицательные",
    "Метки сегментов",
)
SIDE_MENU_BUTTON = '[class*="right_button"]'


def _user_click(page, locator, label: str) -> None:
    locator.wait_for(state="visible", timeout=SLOW)
    box = locator.bounding_box()
    assert box, f"нет геометрии для {label}"
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


UPPERCASE_PATHS = (
    ("font", "font"),
    ("labels", "rules", "final", "positive"),
    ("labels", "rules", "final", "negative"),
    ("labels", "rules", "segment", "positive"),
    ("labels", "rules", "segment", "negative"),
)


def _chart_uppercase_values(value) -> list[list[bool]]:
    """Найти все встроенные chartData и вернуть 5 флагов isUppercase из каждого."""
    results: list[list[bool]] = []

    def visit(node) -> None:
        if isinstance(node, dict):
            contexts = node.get("contexts")
            if isinstance(contexts, dict):
                theme = contexts.get("theme")
                if isinstance(theme, dict):
                    collected: list[bool] = []
                    for path in UPPERCASE_PATHS:
                        cursor = theme
                        for key in path:
                            cursor = cursor.get(key) if isinstance(cursor, dict) else None
                        if isinstance(cursor, dict) and isinstance(cursor.get("isUppercase"), bool):
                            collected.append(cursor["isUppercase"])
                    if len(collected) == len(UPPERCASE_PATHS):
                        results.append(collected)
            for item in node.values():
                visit(item)
        elif isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, str) and node.lstrip().startswith("{"):
            try:
                visit(json.loads(node))
            except (ValueError, TypeError):
                pass

    visit(value)
    return results


@pytest.fixture
def chart_uppercase_page(browser, browser_context_args, auth_storage_state, ui_base_url, api_client, auth_token):
    context = browser.new_context(**browser_context_args, storage_state=auth_storage_state)
    page = context.new_page()
    presentation_id: int | None = None
    try:
        presentation_id = create_chart_presentation(page, ui_base_url, api_client, auth_token)
        yield page, presentation_id
    finally:
        context.close()
        if presentation_id:
            delete_presentation(api_client, auth_token, presentation_id)


def create_chart_presentation(page, ui_base_url, api_client, auth_token) -> int:
    from tests.ui.editor_content_helpers import create_disposable_presentation

    presentation_id = create_disposable_presentation(api_client, auth_token)
    open_presentation(page, ui_base_url, presentation_id)
    click_content_tool(page, "chart")
    click_first_chart_variant(page)
    place_pending_item_on_board(page)
    # Боковое меню выделенного объекта открывается кнопкой «…» в его тулбаре.
    side_button = page.locator(SIDE_MENU_BUTTON).first
    side_button.wait_for(state="visible", timeout=SLOW)
    _user_click(page, side_button, "кнопка меню диаграммы")
    page.locator(LOCAL_TOGGLE).wait_for(state="visible", timeout=SLOW)
    return presentation_id


def test_chart_uppercase_toggle_switches_both_directions(chart_uppercase_page):
    """Позитив и негатив: aria-pressed и повторное переключение идемпотентны."""
    page, _ = chart_uppercase_page
    toggle = page.locator(LOCAL_TOGGLE)
    initial = toggle.get_attribute("aria-pressed")
    assert initial in {"true", "false"}

    _user_click(page, toggle, "верхний регистр диаграммы")
    expected_after_click = "false" if initial == "true" else "true"
    expect(toggle).to_have_attribute("aria-pressed", expected_after_click)

    _user_click(page, toggle, "верхний регистр диаграммы")
    expect(toggle).to_have_attribute("aria-pressed", initial)


def test_chart_uppercase_toggle_activates_with_keyboard(chart_uppercase_page):
    """Клавиатурный путь: Enter меняет состояние ровно один раз."""
    page, _ = chart_uppercase_page
    toggle = page.locator(LOCAL_TOGGLE)
    initial = toggle.get_attribute("aria-pressed")
    toggle.focus()
    expect(toggle).to_be_focused()
    page.keyboard.press("Enter")
    expect(toggle).to_have_attribute("aria-pressed", "false" if initial == "true" else "true")


def _open_chart_side_menu(page) -> None:
    """Выбрать диаграмму на борде и открыть её боковое меню."""
    chart = page.locator('#editorLayer #item_parent[data-type="chart"]').first
    chart.wait_for(state="visible", timeout=SLOW)
    _user_click(page, chart, "диаграмма на борде")
    side_button = page.locator(SIDE_MENU_BUTTON).first
    side_button.wait_for(state="visible", timeout=SLOW)
    _user_click(page, side_button, "кнопка меню диаграммы")
    page.locator(LOCAL_TOGGLE).wait_for(state="visible", timeout=SLOW)


def test_chart_uppercase_persists_after_reload(chart_uppercase_page, ui_base_url, api_client, auth_token):
    """Persistence: включённое состояние и пять путей сохраняются после reopen."""
    page, presentation_id = chart_uppercase_page
    toggle = page.locator(LOCAL_TOGGLE)
    if toggle.get_attribute("aria-pressed") != "true":
        _user_click(page, toggle, "верхний регистр диаграммы")
    expect(toggle).to_have_attribute("aria-pressed", "true")

    def persisted(saved: dict) -> bool:
        return any(all(values) for values in _chart_uppercase_values(saved))

    stored = wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        persisted,
        description="пять флагов isUppercase сохранены в chartData",
        timeout_ms=90_000,
    )
    paths = _chart_uppercase_values(stored)
    assert paths, "в сохранённой презентации нет всех пяти путей isUppercase"
    assert all(all(values) for values in paths), f"не все пять областей включены: {paths}"

    open_presentation(page, ui_base_url, presentation_id)
    _open_chart_side_menu(page)
    reopened = page.locator(LOCAL_TOGGLE)
    expect(reopened).to_have_attribute("aria-pressed", "true")


def test_chart_side_menu_exposes_five_label_areas(chart_uppercase_page):
    """Пять областей меток доступны в боковом меню вместе с контролом регистра."""
    page, _ = chart_uppercase_page
    for title in SIDE_PANELS:
        expect(page.locator(f'div[title="{title}"]').first).to_be_visible()
    expect(page.locator(LOCAL_TOGGLE)).to_be_visible()
