"""Regular regression coverage for native table clipboard operations."""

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
    set_cell_text,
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


def _require_chromium_clipboard(browser_name: str) -> None:
    if browser_name != "chromium":
        pytest.skip("Clipboard API permissions are configured for chromium UI runs only")


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-CLIPBOARD-002: copied cell text can be pasted into another cell")
def test_editor_table_copies_cell_text_to_another_cell(
    authed_page: Page, ui_base_url, editor_tables_presentation, browser_name
):
    _require_chromium_clipboard(browser_name)
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    set_cell_text(authed_page, row=1, column=1, text="Clipboard cell A1")

    single_click_cell(authed_page, row=1, column=1)
    authed_page.keyboard.press("ControlOrMeta+C")
    authed_page.wait_for_function(
        "async expected => (await navigator.clipboard.readText()).includes(expected)",
        arg="Clipboard cell A1",
    )

    single_click_cell(authed_page, row=1, column=2)
    double_click_cell(authed_page, row=1, column=2)
    wait_for_cell_editing_surface(authed_page)
    authed_page.evaluate(
        """
        text => {
            const target = document.querySelector('.template-editable-element');
            if (!target) throw new Error('active table cell editor not found');
            const data = new DataTransfer();
            data.setData('text/plain', text);
            target.dispatchEvent(new ClipboardEvent('paste', {
                clipboardData: data,
                bubbles: true,
                cancelable: true,
            }));
        }
        """,
        "Clipboard cell A1",
    )
    authed_page.keyboard.press("Escape")

    assert_cell_text(authed_page, row=1, column=1, expected_text="Clipboard cell A1")
    assert_cell_text(authed_page, row=1, column=2, expected_text="Clipboard cell A1")
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_editor_health(authed_page, failures, console)
