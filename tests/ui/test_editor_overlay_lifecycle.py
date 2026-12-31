"""Lifecycle contract for public Editor overlays."""

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    open_editor,
)
from utils.ui_overlay import reconcile_public_overlay

pytestmark = pytest.mark.concurrent_safe("owned")


@allure.feature("Editor framework lifecycle")
@allure.story("Public media overlay teardown")
def test_media_overlay_cannot_intercept_next_toolbar_action(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    owned_presentation_factory,
) -> None:
    presentation_id = owned_presentation_factory.create()
    media_requests: list[str] = []
    authed_page.on(
        "request",
        lambda request: media_requests.append(request.url)
        if request.method != "GET" and "media" in request.url.lower()
        else None,
    )

    try:
        open_editor(
            authed_page,
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        )
        media_tool = authed_page.locator('[data-modal-type="media"]')
        text_tool = authed_page.locator('[data-modal-type="text"]')
        expect(media_tool).to_have_count(1)
        media_tool.click()

        media_overlay = authed_page.locator('[class*="menu_item"]').filter(
            has_text="Загрузить"
        )
        expect(media_overlay).to_have_count(1)
        expect(media_overlay).to_be_visible(timeout=10_000)
        method = reconcile_public_overlay(
            authed_page,
            media_overlay,
            next_action=text_tool,
            outside_target=text_tool,
        )

        if method != "outside-click":
            text_tool.click()
        primary_text = authed_page.get_by_text("Основной текст", exact=True)
        expect(primary_text).to_have_count(1)
        expect(primary_text).to_be_visible(timeout=10_000)
        assert method in {"escape", "outside-click"}
        assert media_requests == []
    finally:
        cleanup = owned_presentation_factory.delete(presentation_id)
        assert cleanup.status in {"success", "already_absent"}
