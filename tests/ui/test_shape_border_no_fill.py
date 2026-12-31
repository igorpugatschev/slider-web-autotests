"""Снятие заливки фигуры («Без цвета») не сбрасывает ширину границы.

Oracle: критерий приёмки задачи 28816 — после удаления заливки через быстрое
меню граница сохраняет установленную ширину (>3). Сценарии без толщины
и с нулевой толщиной проверяются отдельно по задаче 29496.
"""

from __future__ import annotations

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    install_shape_style_fixture,
    open_editor,
    wait_for_presentation_json,
)

pytestmark = pytest.mark.concurrent_safe("owned")


@allure.label("source_task", "28816")
@pytest.mark.ui
def test_shape_border_width_preserved_when_fill_removed(
    authed_page: Page, api_client, auth_token, ui_base_url: str, owned_presentation_factory, qa_artifact_dir
) -> None:
    presentation_id = owned_presentation_factory.create()
    try:
        install_shape_style_fixture(api_client, auth_token, presentation_id)
        open_editor(
            authed_page,
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        )
        item = authed_page.locator('#editorLayer #item_parent[data-id="4101"]')
        expect(item).to_be_visible(timeout=20_000)
        item.click()

        width_input = authed_page.locator('[class*="border_width_input"] input').first
        expect(width_input).to_have_value("8", timeout=10_000)

        fill_bubble = authed_page.locator(
            '[class*="bloc_option_color"] .color_bubble_small'
        ).first
        expect(fill_bubble).to_be_visible(timeout=10_000)
        fill_bubble.click()

        no_color = authed_page.locator(
            "div.color_selection_bubble:has(path[stroke='#FF413B'])"
        ).first
        expect(no_color).to_be_visible(timeout=10_000)
        authed_page.screenshot(path=str(qa_artifact_dir / "28816-before-nocolor.png"))
        no_color.click()

        expect(width_input).to_have_value("8", timeout=10_000)
        authed_page.screenshot(path=str(qa_artifact_dir / "28816-after-nocolor.png"))

        payload = wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            presentation_id,
            lambda p: bool(p["slides"][0]["items"])
            and p["slides"][0]["items"][0].get("backgroundColor") == "transparent",
            description="backgroundColor=transparent сохранён в REST",
        )
        shape = next(
            i for i in payload["slides"][0]["items"] if i.get("id") == 4101
        )
        assert shape["stroke"]["width"] == 8, (
            f"28816: граница сброшена после снятия заливки: stroke={shape['stroke']}"
        )
        assert shape["backgroundColor"] == "transparent"
    finally:
        owned_presentation_factory.delete(presentation_id)
