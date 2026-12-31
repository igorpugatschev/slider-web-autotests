"""Regular regression coverage for native table structure actions in the editor."""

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
    add_table_column_right,
    add_table_row_below,
    assert_cell_text,
    assert_table_shape,
    assert_table_visible_cells,
    create_table,
    delete_table_column,
    delete_table_row,
    enter_table_cell_selection_mode,
    merge_selected_table_cells,
    open_table_cell_context_menu,
    read_editor_tables_state,
    select_table_cell_range,
    set_cell_text,
    split_selected_table_cell,
)


@pytest.fixture(scope="function")
def editor_tables_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_tables_editor(page: Page, ui_base_url, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-STRUCT-002: add and delete rows from cell menu")
def test_editor_table_adds_and_deletes_row_from_cell_menu(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    enter_table_cell_selection_mode(authed_page, row=1, column=1)
    open_table_cell_context_menu(authed_page, row=1, column=1)
    add_table_row_below(authed_page)
    assert_table_shape(authed_page, rows=4, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=12)

    open_table_cell_context_menu(authed_page, row=1, column=1)
    delete_table_row(authed_page)
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=9)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-STRUCT-003: add and delete columns from cell menu")
def test_editor_table_adds_and_deletes_column_from_cell_menu(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    enter_table_cell_selection_mode(authed_page, row=1, column=1)
    open_table_cell_context_menu(authed_page, row=1, column=1)
    add_table_column_right(authed_page)
    assert_table_shape(authed_page, rows=3, columns=4)
    assert_table_visible_cells(authed_page, visible_cells=12)

    open_table_cell_context_menu(authed_page, row=1, column=1)
    delete_table_column(authed_page)
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=9)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-STRUCT-004: merge and split selected cell range")
def test_editor_table_merges_and_splits_selected_cell_range(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    enter_table_cell_selection_mode(authed_page, row=1, column=1)
    select_table_cell_range(authed_page, start_row=1, start_column=1, end_row=2, end_column=2)
    open_table_cell_context_menu(authed_page, row=1, column=1, preserve_selection=True)
    merge_selected_table_cells(authed_page)

    merged_state = read_editor_tables_state(authed_page)
    merged_table = merged_state["tables"][0]
    assert merged_table["visibleCells"] < 9, f"Merge не уменьшил число видимых ячеек: {merged_state}"

    open_table_cell_context_menu(authed_page, row=1, column=1)
    split_selected_table_cell(authed_page)
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=9)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-STRUCT-005: merged cell accepts text entry")
def test_editor_table_merged_cell_accepts_text_entry(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    enter_table_cell_selection_mode(authed_page, row=1, column=1)
    select_table_cell_range(authed_page, start_row=1, start_column=1, end_row=2, end_column=2)
    open_table_cell_context_menu(authed_page, row=1, column=1, preserve_selection=True)
    merge_selected_table_cells(authed_page)

    merged_state = read_editor_tables_state(authed_page)
    merged_table = merged_state["tables"][0]
    assert merged_table["visibleCells"] < 9, f"Merge не уменьшил число видимых ячеек: {merged_state}"

    set_cell_text(authed_page, row=1, column=1, text="Merged cell value")
    assert_cell_text(authed_page, row=1, column=1, expected_text="Merged cell value")

    open_table_cell_context_menu(authed_page, row=1, column=1)
    split_selected_table_cell(authed_page)
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=9)
    assert_editor_health(authed_page, failures, console)
