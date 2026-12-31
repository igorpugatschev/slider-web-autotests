"""Desktop-only Editor shell contract."""

from __future__ import annotations

import math

import allure
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
)
from tests.ui.editor_regression_helpers import (
    assert_editor_runtime_identity,
    open_owned_editor,
    presentation_is_absent,
)


DESKTOP_VIEWPORTS = (
    {"width": 1440, "height": 900},
    {"width": 1280, "height": 720},
)
SHELL_CONTROL_IDS = (
    "debug-menu-button",
    "export-btn",
    "preview-button",
    "show-templates-btn",
)


def _assert_inside_viewport(box: dict, viewport: dict[str, int]) -> None:
    assert all(math.isfinite(box[key]) for key in ("x", "y", "width", "height"))
    assert box["width"] > 0 and box["height"] > 0
    assert 0 <= box["x"] < viewport["width"]
    assert 0 <= box["y"] < viewport["height"]
    assert box["x"] + box["width"] <= viewport["width"]
    assert box["y"] + box["height"] <= viewport["height"]


@allure.feature("Editor web contract")
@allure.story("Desktop shell visibility, actionability and stable overflow")
def test_desktop_editor_shell_is_visible_actionable_and_stable(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    presentation_id = create_disposable_presentation(api_client, auth_token)
    deleted = 0
    try:
        authed_page.set_viewport_size(DESKTOP_VIEWPORTS[0])
        open_owned_editor(authed_page, ui_base_url, presentation_id)

        for viewport in DESKTOP_VIEWPORTS:
            authed_page.set_viewport_size(viewport)
            layer = authed_page.locator("#editorLayer")
            board = layer.locator("#board")
            expect(layer).to_have_count(1)
            expect(layer).to_be_visible(timeout=10_000)
            expect(board).to_have_count(1)
            expect(board).to_be_visible(timeout=10_000)
            board_box = board.bounding_box()
            assert board_box is not None
            assert board_box["width"] > 0 and board_box["height"] > 0

            for test_id in SHELL_CONTROL_IDS:
                control = authed_page.get_by_test_id(test_id)
                expect(control).to_have_count(1)
                expect(control).to_be_visible(timeout=10_000)
                expect(control).to_be_enabled(timeout=10_000)
                control.click(trial=True)
                box = control.bounding_box()
                assert box is not None
                _assert_inside_viewport(box, viewport)
    finally:
        result = delete_presentation(api_client, auth_token, presentation_id)
        assert result.status in {"success", "already_absent"}
        deleted += 1
        assert presentation_is_absent(api_client, auth_token, presentation_id)
        assert deleted == 1
