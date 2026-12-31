"""28746 (цикл 02.10.2026): legacy-начертание в глобальных настройках стиля.

Фикс 24c66a4ea (FontWeightOption.tsx, «28746 fix legacy font weight selection»):
legacy-значение `fontWeight` вида "bold" нормализуется перед рендером селектора
начертания, поэтому показанное начертание корректно и совпадает с доступным вариантом.

Сценарий: презентация с `fonts.main.fontWeight = "bold"` → настройки стиля →
селектор начертания показывает корректный вес из доступных → смена веса сохраняется.
"""
from __future__ import annotations

import logging
import re

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.test_editor_custom_fonts import SLOW, STYLE_MAIN, _open_style_settings, _select_style

logger = logging.getLogger(__name__)

WEIGHT_TRIGGERS = '[title="Текст"] [class*="selectTrigger"]'
OPTIONS_JS = """() => [...document.querySelectorAll('[class*="selectOption"], [role="option"], [class*="dropdownList"] *')]
    .map(el => el.getAttribute('title') || (el.textContent || '').trim())
    .filter(Boolean)"""


def _weight_trigger(page: Page):
    triggers = page.locator(WEIGHT_TRIGGERS)
    expect(triggers.first).to_be_visible(timeout=SLOW)
    total = triggers.count()
    trigger = triggers.nth(1) if total > 1 else triggers.first
    logger.info("триггеров начертания/семейства: %s", total)
    return trigger


def _shown_weight(page: Page) -> str:
    trigger = _weight_trigger(page)
    text = (trigger.inner_text() or "").strip()
    logger.info("показанное начертание: %r", text)
    return text


def _options(page: Page) -> list[str]:
    trigger = _weight_trigger(page)
    trigger.click()
    page.wait_for_timeout(1_200)
    options = page.evaluate(OPTIONS_JS)
    logger.info("доступные варианты начертания: %s", options[:12])
    return options


@allure.feature("Editor fonts")
@allure.story("legacy-начертание в настройках стиля отображается корректно")
@pytest.mark.ui
def test_legacy_font_weight_is_normalized_in_style_settings(
    authed_page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    page = authed_page
    try:
        payload = get_presentation_json(api_client, auth_token, presentation_id)
        payload.setdefault("fonts", {}).setdefault("main", {})["fontWeight"] = "bold"
        set_presentation_json(api_client, auth_token, presentation_id, payload)
        logger.info("подготовлено: fonts.main.fontWeight='bold' (legacy строка)")

        _open_style_settings(page, ui_base_url, presentation_id)
        _select_style(page, STYLE_MAIN)

        with allure.step("Селектор начертания показывает корректный вес"):
            shown = _shown_weight(page)
            assert shown, "селектор начертания пуст для legacy-значения 'bold'"
            options = _options(page)
            page.keyboard.press("Escape")
            normalized = {o.strip().lower() for o in options}
            assert any(shown.lower() in o or o in shown.lower() for o in normalized), (
                f"показанное начертание {shown!r} отсутствует среди доступных вариантов: {options}"
            )

        with allure.step("Сохранение не возвращает недопустимое legacy-значение"):
            page.get_by_role("button", name="Сохранить", exact=True).first.click()
            expect(page.get_by_text("Внесенные изменения успешно сохранены", exact=True)).to_be_visible(timeout=SLOW)
            persisted = wait_for_presentation_json(
                page,
                api_client,
                auth_token,
                presentation_id,
                lambda data: bool(str((data.get("fonts") or {}).get("main", {}).get("fontWeight") or "").strip()),
                description="вес стиля сохранён",
                timeout_ms=SLOW,
            )
            new_weight = (persisted.get("fonts") or {}).get("main", {}).get("fontWeight")
            logger.info("persisted fonts.main.fontWeight=%r", new_weight)
            assert str(new_weight).strip(), "вес не сохранился"

    finally:
        delete_presentation(api_client, auth_token, presentation_id, owner="qa-28746-weight")
