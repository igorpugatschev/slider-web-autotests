"""Regular regression coverage for creating native tables in the editor."""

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
    TABLE_PICKER_CELL_SELECTOR,
    assert_table_shape,
    create_table,
    open_table_picker,
)


@pytest.fixture(scope="function")
def editor_tables_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_tables_editor(page: Page, ui_base_url, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-CREATE-001: table picker exposes exactly 100 logical cells")
def test_editor_table_picker_exposes_strict_logical_grid(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    open_table_picker(authed_page)
    assert authed_page.locator(TABLE_PICKER_CELL_SELECTOR).count() == 100
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-CREATE-002: selected picker size creates matching native table")
@pytest.mark.parametrize(
    ("rows", "columns"),
    [
        pytest.param(1, 1, id="edit-table-create-1x1"),
        pytest.param(3, 3, id="edit-table-create-3x3"),
        pytest.param(10, 10, id="edit-table-create-10x10"),
    ],
)
def test_editor_creates_table_with_selected_size(
    authed_page: Page, ui_base_url, editor_tables_presentation, rows, columns
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=rows, columns=columns)
    assert_table_shape(authed_page, rows=rows, columns=columns)
    assert_editor_health(authed_page, failures, console)
