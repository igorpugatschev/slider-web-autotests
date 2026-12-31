"""Regular regression coverage for editing native table cells in the editor."""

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
    assert_cell_text,
    assert_table_shape,
    create_table,
    double_click_cell,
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


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-EDIT-001: single click selects a cell without breaking table state")
def test_editor_table_single_click_keeps_table_selectable(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    single_click_cell(authed_page, row=1, column=1)
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-EDIT-002: double click enables text entry inside a cell")
def test_editor_table_double_click_enters_text_inside_cell(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    single_click_cell(authed_page, row=1, column=1)
    double_click_cell(authed_page, row=1, column=1)
    wait_for_cell_editing_surface(authed_page)
    type_cell_text(authed_page, "A1 regular regression")

    assert_cell_text(authed_page, row=1, column=1, expected_text="A1 regular regression")
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-EDIT-003: table stores text, numbers and Cyrillic values across cells")
def test_editor_table_edits_multiple_cells_with_mixed_values(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    values = [
        (1, 1, "Header A"),
        (2, 2, "348957394"),
        (3, 3, "Кириллица QA"),
    ]
    for row, column, text in values:
        single_click_cell(authed_page, row=row, column=column)
        double_click_cell(authed_page, row=row, column=column)
        wait_for_cell_editing_surface(authed_page)
        type_cell_text(authed_page, text)

    for row, column, text in values:
        assert_cell_text(authed_page, row=row, column=column, expected_text=text)
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_editor_health(authed_page, failures, console)
