"""UI content creation coverage for the Slider AI editor.

AI generation inside the editor is intentionally out of scope here: it remains
manual-only. These tests cover non-AI creation/editing surfaces that are
business-critical and currently automatable with stable runtime contracts.
"""

import base64

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    CONTENT_TOOL_EXPECTATIONS,
    assert_chart_popover_closed,
    assert_editor_health,
    assert_media_upload_popover_closed,
    assert_shape_popover_closed,
    assert_table_popover_closed,
    assert_text_popover_closed,
    click_content_tool,
    click_first_chart_variant,
    click_first_shape_variant,
    click_text_option,
    click_table_cell,
    place_pending_item_on_board,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
    upload_local_image,
)


SMALL_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


@pytest.fixture(scope="function")
def editor_content_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _write_small_png(tmp_path):
    path = tmp_path / "slider-ai-editor-content.png"
    path.write_bytes(base64.b64decode(SMALL_PNG_B64))
    return path


@allure.feature("Editor content")
@allure.story("EDIT-CONTENT-001: non-AI creation menus are available")
def test_editor_non_ai_creation_menus_available(
    authed_page: Page, ui_base_url, editor_content_presentation
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_content_presentation}",
    )

    for modal_type, expected_texts in CONTENT_TOOL_EXPECTATIONS.items():
        click_content_tool(authed_page, modal_type)
        for text in expected_texts:
            expect(authed_page.get_by_text(text, exact=True).first).to_be_visible(timeout=10_000)

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor content")
@allure.story("EDIT-CONTENT-002: text creation does not break editor")
def test_editor_creates_text_without_crash(
    authed_page: Page, ui_base_url, editor_content_presentation
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_content_presentation}",
    )

    click_content_tool(authed_page, "text")
    click_text_option(authed_page, "Основной текст")
    assert_text_popover_closed(authed_page)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor content")
@allure.story("EDIT-CONTENT-003: table creation does not break editor")
def test_editor_creates_table_without_crash(
    authed_page: Page, ui_base_url, editor_content_presentation
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_content_presentation}",
    )

    click_content_tool(authed_page, "table")
    click_table_cell(authed_page, row=2, column=2)
    assert_table_popover_closed(authed_page)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor content")
@allure.story("EDIT-CONTENT-004: chart creation does not break editor")
def test_editor_creates_chart_without_crash(
    authed_page: Page, ui_base_url, editor_content_presentation
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_content_presentation}",
    )

    click_content_tool(authed_page, "chart")
    click_first_chart_variant(authed_page)
    assert_chart_popover_closed(authed_page)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor content")
@allure.story("EDIT-CONTENT-005: shape placement does not break editor")
def test_editor_places_shape_without_crash(
    authed_page: Page, ui_base_url, editor_content_presentation
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_content_presentation}",
    )

    click_content_tool(authed_page, "shape")
    click_first_shape_variant(authed_page)
    place_pending_item_on_board(authed_page)
    assert_shape_popover_closed(authed_page)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor content")
@allure.story("EDIT-CONTENT-006: local image upload creates media item without crash")
def test_editor_uploads_local_image_without_crash(
    authed_page: Page, ui_base_url, editor_content_presentation, tmp_path
):
    image_path = _write_small_png(tmp_path)
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_content_presentation}",
    )

    click_content_tool(authed_page, "media")
    expect(authed_page.get_by_text("Загрузить", exact=True).first).to_be_visible(timeout=10_000)
    upload_local_image(authed_page, image_path)
    assert_media_upload_popover_closed(authed_page)
    assert_editor_health(authed_page, failures, console)
