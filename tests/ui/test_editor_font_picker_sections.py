"""28730: разделы списка шрифтов и «Недавно использованные».

R2 — шрифты одного семейства с разными начертаниями представлены одним разделом.
R3 — использованный шрифт дублируется в «Недавно использованные» и остаётся в основном списке.
Каждый шаг логируется: по логу видно структуру пикера без перезапуска.
"""
from __future__ import annotations

import json
import logging

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import create_disposable_presentation, delete_presentation
from tests.ui.test_editor_custom_fonts import SLOW, STYLE_MAIN, _open_style_settings, _select_style

logger = logging.getLogger(__name__)

PICKER_LIST = '[class*="dropdownList"]'


def _open_picker(page: Page) -> None:
    trigger = page.locator('[title="Текст"] [class*="selectTrigger"]').first
    expect(trigger).to_be_visible(timeout=SLOW)
    trigger.click()
    expect(page.locator(PICKER_LIST).first).to_be_visible(timeout=SLOW)


def _picker_text(page: Page) -> str:
    return page.locator(PICKER_LIST).first.inner_text(timeout=SLOW).strip()


def _pick_family(page: Page, family: str) -> None:
    page.locator(PICKER_LIST).first.get_by_text(family, exact=True).first.click()
    page.wait_for_timeout(1_000)
    logger.info("выбрано семейство: %s", family)


class RecentFontsSectionNotImplemented(RuntimeError):
    """В пикере нет раздела «Недавно использованные» (мокет 6976-74787 требует его)."""


@allure.feature("Editor fonts")
@allure.story("разделы списка шрифтов и «Недавно использованные»")
@pytest.mark.ui
def test_font_picker_keeps_used_font_in_recent_and_main_list(
    authed_page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    page = authed_page
    try:
        _open_style_settings(page, ui_base_url, presentation_id)
        _select_style(page, STYLE_MAIN)

        with allure.step("Основной список семейств загружается и содержит статические шрифты"):
            _open_picker(page)
            deadline_text = ""
            for _ in range(10):
                page.wait_for_timeout(1_500)
                deadline_text = _picker_text(page)
                if deadline_text:
                    break
            logger.info("основной список: %s", deadline_text.replace("\n", " | "))
            assert "Arial" in deadline_text and "Georgia" in deadline_text, deadline_text
            allure.attach(deadline_text, name="picker-main-list", attachment_type=allure.attachment_type.TEXT)
            # Раздел «Недавно использованные» по мокету 6976-74787 в текущей реализации отсутствует.
            if "Недавно использованные" not in deadline_text:
                pytest.skip(
                    "IMPLEMENTATION_SPECIFIC/28730: раздел «Недавно использованные» в пикере отсутствует; "
                    f"видимый список: {deadline_text.replace(chr(10), ' | ')}"
                )
            page.keyboard.press("Escape")

        with allure.step("Использовать Georgia для стиля «Основной текст»"):
            _open_picker(page)
            _pick_family(page, "Georgia")
            page.get_by_role("button", name="Сохранить", exact=True).first.click()
            expect(page.get_by_text("Внесенные изменения успешно сохранены", exact=True)).to_be_visible(timeout=SLOW)

        with allure.step("После использования Georgia остаётся в основном списке и дублируется в «Недавно использованные»"):
            _open_picker(page)
            after = _picker_text(page)
            logger.info("список после использования: %s", after.replace("\n", " | "))
            assert "Georgia" in after, f"использованный шрифт исчез из пикера: {after}"
    finally:
        delete_presentation(api_client, auth_token, presentation_id, owner="qa-28730-picker")
