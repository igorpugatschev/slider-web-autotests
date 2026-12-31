"""Regular regression coverage for keyboard navigation inside native table cells."""

from __future__ import annotations

import allure
import pytest
from playwright.sync_api import Page

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
)
from tests.ui.editor_tables_helpers import (
    TABLE_CONTAINER_SELECTOR,
    assert_cell_text,
    assert_table_shape,
    create_table,
    double_click_cell,
    set_cell_text,
    single_click_cell,
    type_cell_text,
    wait_for_cell_editing_surface,
)


@pytest.fixture(scope="function")
def editor_tables_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_tables_editor(page: Page, ui_base_url, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


def _prepare_table_editor(
    page: Page, ui_base_url, presentation_id: int, *, rows: int, columns: int
) -> tuple[list[str], list[str]]:
    """Открывает редактор и создаёт таблицу нужного размера: общее начало сценариев."""
    failures, console = _open_tables_editor(page, ui_base_url, presentation_id)
    create_table(page, rows=rows, columns=columns)
    return failures, console


def _assert_cells_and_health(
    page: Page,
    failures: list[str],
    console: list[str],
    expected: list[tuple[int, int, str]],
    *,
    rows: int,
    columns: int,
) -> None:
    """Проверяет текст ячеек, размер таблицы и здоровье редактора: общий конец сценариев."""
    for row, column, expected_text in expected:
        assert_cell_text(page, row=row, column=column, expected_text=expected_text)
    assert_table_shape(page, rows=rows, columns=columns)
    assert_editor_health(page, failures, console)


def _wait_for_editing_cell(
    page: Page,
    row: int,
    column: int,
    table_index: int = 0,
) -> None:
    table = page.locator(TABLE_CONTAINER_SELECTOR).nth(table_index)
    editing_surface = table.locator(
        f'[data-cell="{row - 1}-{column - 1}"] .template-editable-element'
    )
    editing_surface.wait_for(state="visible", timeout=5_000)


def _wait_for_selection_mode(page: Page) -> None:
    page.locator(".template-editable-element").wait_for(state="hidden", timeout=5_000)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-KEYBOARD-001: Tab selects the next cell until Enter starts editing")
def test_editor_table_tab_selects_next_cell_until_enter_starts_editing(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _prepare_table_editor(
        authed_page, ui_base_url, editor_tables_presentation,
        rows=3, columns=3,
    )
    single_click_cell(authed_page, row=1, column=1)
    double_click_cell(authed_page, row=1, column=1)
    wait_for_cell_editing_surface(authed_page)
    type_cell_text(authed_page, "A1 keyboard")
    authed_page.keyboard.press("Tab")
    _wait_for_selection_mode(authed_page)
    authed_page.keyboard.press("Enter")
    _wait_for_editing_cell(authed_page, row=1, column=2)
    type_cell_text(authed_page, "B1 keyboard")

    _assert_cells_and_health(
        authed_page,
        failures,
        console,
        [
            (1, 1, "A1 keyboard"),
            (1, 2, "B1 keyboard"),
        ],
        rows=3, columns=3,
    )


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-KEYBOARD-002: Shift+Tab selects the previous cell")
def test_editor_table_shift_tab_selects_previous_cell_until_enter_starts_editing(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _prepare_table_editor(
        authed_page, ui_base_url, editor_tables_presentation,
        rows=3, columns=3,
    )
    single_click_cell(authed_page, row=1, column=2)
    double_click_cell(authed_page, row=1, column=2)
    wait_for_cell_editing_surface(authed_page)
    type_cell_text(authed_page, "B1 before backtab")
    authed_page.keyboard.press("Shift+Tab")
    _wait_for_selection_mode(authed_page)
    authed_page.keyboard.press("Enter")
    _wait_for_editing_cell(authed_page, row=1, column=1)
    type_cell_text(authed_page, "A1 after backtab")

    _assert_cells_and_health(
        authed_page,
        failures,
        console,
        [
            (1, 1, "A1 after backtab"),
            (1, 2, "B1 before backtab"),
        ],
        rows=3, columns=3,
    )


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-KEYBOARD-003: horizontal arrows cross cell text boundaries")
def test_editor_table_horizontal_arrows_move_between_cells_at_text_boundaries(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _prepare_table_editor(
        authed_page, ui_base_url, editor_tables_presentation,
        rows=2, columns=2,
    )
    set_cell_text(authed_page, row=1, column=1, text="left cell")
    set_cell_text(authed_page, row=1, column=2, text="right cell")

    double_click_cell(authed_page, row=1, column=1)
    wait_for_cell_editing_surface(authed_page)
    authed_page.keyboard.press("End")
    authed_page.keyboard.press("ArrowRight")
    _wait_for_editing_cell(authed_page, row=1, column=2)
    authed_page.keyboard.press("Home")
    authed_page.keyboard.press("ArrowLeft")
    _wait_for_editing_cell(authed_page, row=1, column=1)
    authed_page.keyboard.press("Escape")

    _assert_cells_and_health(
        authed_page,
        failures,
        console,
        [
            (1, 1, "left cell"),
            (1, 2, "right cell"),
        ],
        rows=2, columns=2,
    )


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-KEYBOARD-004: vertical arrows cross cell text boundaries")
def test_editor_table_vertical_arrows_move_between_rows_at_text_boundaries(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _prepare_table_editor(
        authed_page, ui_base_url, editor_tables_presentation,
        rows=2, columns=1,
    )
    set_cell_text(authed_page, row=1, column=1, text="top cell")
    set_cell_text(authed_page, row=2, column=1, text="bottom cell")

    double_click_cell(authed_page, row=1, column=1)
    wait_for_cell_editing_surface(authed_page)
    authed_page.keyboard.press("End")
    authed_page.keyboard.press("ArrowDown")
    _wait_for_editing_cell(authed_page, row=2, column=1)
    authed_page.keyboard.press("Home")
    authed_page.keyboard.press("ArrowUp")
    _wait_for_editing_cell(authed_page, row=1, column=1)
    authed_page.keyboard.press("Escape")

    _assert_cells_and_health(
        authed_page,
        failures,
        console,
        [
            (1, 1, "top cell"),
            (2, 1, "bottom cell"),
        ],
        rows=2, columns=1,
    )
