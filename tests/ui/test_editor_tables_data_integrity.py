"""Regular regression coverage for table data integrity after structure actions."""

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
    assert_table_cell_texts,
    assert_table_shape,
    assert_table_visible_cells,
    create_table,
    delete_table_column,
    delete_table_row,
    enter_table_cell_selection_mode,
    fill_table_cells,
    open_table_cell_context_menu,
)


@pytest.fixture(scope="function")
def editor_tables_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_tables_editor(page: Page, ui_base_url, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-DATA-001: add and delete trailing row preserves existing cell text")
def test_editor_table_preserves_text_after_add_delete_trailing_row(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    values = [(1, 1, "Keep A1"), (2, 2, "Keep B2"), (3, 3, "Keep C3")]
    fill_table_cells(authed_page, values)

    enter_table_cell_selection_mode(authed_page, row=3, column=3)
    open_table_cell_context_menu(authed_page, row=3, column=3)
    add_table_row_below(authed_page)
    assert_table_shape(authed_page, rows=4, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=12)
    assert_table_cell_texts(authed_page, values)

    open_table_cell_context_menu(authed_page, row=4, column=1)
    delete_table_row(authed_page)
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=9)
    assert_table_cell_texts(authed_page, values)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-DATA-002: add and delete trailing column preserves existing cell text")
def test_editor_table_preserves_text_after_add_delete_trailing_column(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    values = [(1, 1, "Keep A1"), (2, 2, "Keep B2"), (3, 3, "Keep C3")]
    fill_table_cells(authed_page, values)

    enter_table_cell_selection_mode(authed_page, row=3, column=3)
    open_table_cell_context_menu(authed_page, row=3, column=3)
    add_table_column_right(authed_page)
    assert_table_shape(authed_page, rows=3, columns=4)
    assert_table_visible_cells(authed_page, visible_cells=12)
    assert_table_cell_texts(authed_page, values)

    open_table_cell_context_menu(authed_page, row=1, column=4)
    delete_table_column(authed_page)
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=9)
    assert_table_cell_texts(authed_page, values)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-DATA-003: add row below shifts neighbor data without loss")
def test_editor_table_add_row_below_shifts_neighbor_data(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    values = [(1, 1, "Stay A1"), (2, 2, "Anchor B2"), (3, 3, "Shift C3")]
    fill_table_cells(authed_page, values)

    enter_table_cell_selection_mode(authed_page, row=2, column=2)
    open_table_cell_context_menu(authed_page, row=2, column=2)
    add_table_row_below(authed_page)

    assert_table_shape(authed_page, rows=4, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=12)
    assert_cell_text(authed_page, row=1, column=1, expected_text="Stay A1")
    assert_cell_text(authed_page, row=2, column=2, expected_text="Anchor B2")
    assert_cell_text(authed_page, row=4, column=3, expected_text="Shift C3")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-DATA-004: add column right shifts neighbor data without loss")
def test_editor_table_add_column_right_shifts_neighbor_data(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    values = [(1, 1, "Stay A1"), (2, 2, "Anchor B2"), (3, 3, "Shift C3")]
    fill_table_cells(authed_page, values)

    enter_table_cell_selection_mode(authed_page, row=2, column=2)
    open_table_cell_context_menu(authed_page, row=2, column=2)
    add_table_column_right(authed_page)

    assert_table_shape(authed_page, rows=3, columns=4)
    assert_table_visible_cells(authed_page, visible_cells=12)
    assert_cell_text(authed_page, row=1, column=1, expected_text="Stay A1")
    assert_cell_text(authed_page, row=2, column=2, expected_text="Anchor B2")
    assert_cell_text(authed_page, row=3, column=4, expected_text="Shift C3")
    assert_editor_health(authed_page, failures, console)
