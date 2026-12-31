"""Regular regression coverage for native table cell text boundaries."""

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
@allure.story("EDIT-TABLE-TEXT-001: long cell text stays inside native table")
def test_editor_table_accepts_long_cell_text_without_losing_shape(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    long_text = (
        "Длинный текст Web tables regression: "
        "проверяем перенос, сохранение кириллицы, цифр 1234567890 и "
        "то, что ячейка остаётся частью native table."
    )
    single_click_cell(authed_page, row=1, column=1)
    double_click_cell(authed_page, row=1, column=1)
    wait_for_cell_editing_surface(authed_page)
    authed_page.keyboard.insert_text(long_text)
    authed_page.keyboard.press("Escape")

    assert_cell_text(authed_page, row=1, column=1, expected_text="Длинный текст Web tables regression")
    assert_cell_text(authed_page, row=1, column=1, expected_text="1234567890")
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-TEXT-002: multiline cell text stays readable")
def test_editor_table_accepts_multiline_cell_text_without_breaking_grid(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    single_click_cell(authed_page, row=2, column=2)
    double_click_cell(authed_page, row=2, column=2)
    wait_for_cell_editing_surface(authed_page)
    authed_page.keyboard.insert_text("Строка 1\nСтрока 2\nСтрока 3")
    authed_page.keyboard.press("Escape")

    assert_cell_text(authed_page, row=2, column=2, expected_text="Строка 1")
    assert_cell_text(authed_page, row=2, column=2, expected_text="Строка 2")
    assert_cell_text(authed_page, row=2, column=2, expected_text="Строка 3")
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_editor_health(authed_page, failures, console)
