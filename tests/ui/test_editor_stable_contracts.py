"""Stable CSS/XPath contract coverage for the Slider AI editor.

These tests intentionally avoid AI generation and strict canvas assertions.
They cover durable runtime contracts available today: data-testid,
data-modal-type, scoped board containers, XPath-visible popover menu items and
test-stand-only debug instrumentation.
"""

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    CONTENT_TOOL_EXPECTATIONS,
    CONTENT_TOOL_LABELS,
    DEBUG_MENU_ITEMS,
    assert_editor_health,
    assert_menu_items_by_xpath,
    click_content_tool,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
)


@pytest.fixture(scope="function")
def editor_contract_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_contract_editor(page: Page, ui_base_url, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-001: editor layer and board have stable CSS anchors")
def test_editor_layer_and_board_css_contracts(
    authed_page: Page, ui_base_url, editor_contract_presentation
):
    failures, console = _open_contract_editor(authed_page, ui_base_url, editor_contract_presentation)

    editor_layer = authed_page.locator("#editorLayer")
    expect(editor_layer).to_be_visible(timeout=10_000)
    assert editor_layer.count() == 1, "Ожидали ровно один #editorLayer"

    editor_board = editor_layer.locator("#board")
    expect(editor_board).to_be_visible(timeout=10_000)
    assert editor_board.count() == 1, "Ожидали ровно один #board внутри #editorLayer"

    box = editor_board.bounding_box()
    assert box and box["width"] > 100 and box["height"] > 100, (
        f"Рабочая область board выглядит неотрисованной: {box}"
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-002: content tools have unique data-modal-type contracts")
def test_editor_content_tool_css_contracts_are_unique(
    authed_page: Page, ui_base_url, editor_contract_presentation
):
    failures, console = _open_contract_editor(authed_page, ui_base_url, editor_contract_presentation)

    for modal_type, label in CONTENT_TOOL_LABELS.items():
        tool = authed_page.locator(f'[data-modal-type="{modal_type}"]')
        assert tool.count() == 1, f"Content tool {modal_type!r} не уникален"
        expect(tool).to_be_visible(timeout=10_000)
        expect(tool).to_contain_text(label, timeout=10_000)

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-003: text/media/3D popovers expose stable XPath menu items")
@pytest.mark.parametrize(
    ("modal_type", "expected_items"),
    [
        ("text", CONTENT_TOOL_EXPECTATIONS["text"]),
        ("media", CONTENT_TOOL_EXPECTATIONS["media"]),
        ("3d", CONTENT_TOOL_EXPECTATIONS["3d"]),
    ],
)
def test_editor_menu_items_available_by_xpath(
    authed_page: Page, ui_base_url, editor_contract_presentation, modal_type, expected_items
):
    failures, console = _open_contract_editor(authed_page, ui_base_url, editor_contract_presentation)

    click_content_tool(authed_page, modal_type)
    assert_menu_items_by_xpath(authed_page, expected_items)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-004: shape popover exposes stable variant grid")
def test_editor_shape_grid_css_contract(
    authed_page: Page, ui_base_url, editor_contract_presentation
):
    failures, console = _open_contract_editor(authed_page, ui_base_url, editor_contract_presentation)

    click_content_tool(authed_page, "shape")
    expect(authed_page.locator("xpath=//*[normalize-space()='Фигуры']").first).to_be_visible(timeout=10_000)
    expect(authed_page.locator("xpath=//*[normalize-space()='Линии']").first).to_be_visible(timeout=10_000)
    variants = authed_page.locator('[class*="dropdowng_grid__item"]')
    expect(variants.first).to_be_visible(timeout=10_000)
    assert variants.count() >= 19, "Ожидали не меньше 19 вариантов фигур/линий"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-005: table popover exposes stable cell grid")
def test_editor_table_grid_css_contract(
    authed_page: Page, ui_base_url, editor_contract_presentation
):
    failures, console = _open_contract_editor(authed_page, ui_base_url, editor_contract_presentation)

    click_content_tool(authed_page, "table")
    cells = authed_page.locator('[class*="cell_peaker"]')
    expect(cells.first).to_be_visible(timeout=10_000)
    assert cells.count() >= 100, "Ожидали стабильную сетку выбора размера таблицы"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-006: chart popover exposes stable chart-button variants")
def test_editor_chart_buttons_css_contract(
    authed_page: Page, ui_base_url, editor_contract_presentation
):
    failures, console = _open_contract_editor(authed_page, ui_base_url, editor_contract_presentation)

    click_content_tool(authed_page, "chart")
    chart_buttons = authed_page.get_by_test_id("chart-button")
    expect(chart_buttons.first).to_be_visible(timeout=10_000)
    assert chart_buttons.count() == 4, "Ожидали 4 стабильных варианта диаграмм"
    for label in ("Линейная", "Круговая", "Пузырьковая", "Точечная"):
        expect(authed_page.locator(f"xpath=//*[normalize-space()='{label}']").first).to_be_visible(
            timeout=10_000
        )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-007: 3D popover exposes stable tab contracts")
def test_editor_3d_tab_xpath_contract(
    authed_page: Page, ui_base_url, editor_contract_presentation
):
    failures, console = _open_contract_editor(authed_page, ui_base_url, editor_contract_presentation)

    click_content_tool(authed_page, "3d")
    assert_menu_items_by_xpath(authed_page, CONTENT_TOOL_EXPECTATIONS["3d"])
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-008: toolbar data-testid controls are stable and enabled")
def test_editor_toolbar_testid_contracts(
    authed_page: Page, ui_base_url, ui_presentation_id
):
    failures, console = _open_contract_editor(authed_page, ui_base_url, ui_presentation_id)

    for test_id in ("export-btn", "preview-button", "show-templates-btn"):
        control = authed_page.get_by_test_id(test_id)
        assert control.count() == 1, f"Toolbar control {test_id!r} не уникален"
        expect(control).to_be_visible(timeout=10_000)
        expect(control).to_be_enabled(timeout=10_000)

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-010: template toolbar action opens a stable template surface")
def test_editor_templates_toolbar_action_contract(
    authed_page: Page, ui_base_url, ui_presentation_id
):
    """Covers Figma states: template change popup/window is reachable."""
    failures, console = _open_contract_editor(authed_page, ui_base_url, ui_presentation_id)

    templates_button = authed_page.get_by_test_id("show-templates-btn")
    expect(templates_button).to_be_visible(timeout=10_000)
    templates_button.click()

    expect(authed_page.get_by_text("Шаблоны", exact=True).first).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor stable selectors")
@allure.story("EDIT-CONTRACT-009: test-stand debug menu exposes QA oracle tabs")
def test_editor_test_stand_debug_menu_xpath_contract(
    authed_page: Page, ui_base_url, ui_presentation_id
):
    failures, console = _open_contract_editor(authed_page, ui_base_url, ui_presentation_id)

    debug_button = authed_page.get_by_test_id("debug-menu-button")
    if debug_button.count() == 0:
        pytest.skip("debug-menu-button недоступен в текущем UI-контексте olddev")
    expect(debug_button).to_be_visible(timeout=10_000)
    debug_button.click()
    for item in DEBUG_MENU_ITEMS:
        expect(authed_page.locator(f"xpath=//*[normalize-space()='{item}']").first).to_be_visible(
            timeout=10_000
        )

    assert_editor_health(authed_page, failures, console)
