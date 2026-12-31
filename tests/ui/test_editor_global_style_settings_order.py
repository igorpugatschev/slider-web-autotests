"""STYLE-ORDER-01..05 — доработка глобальных настроек стиля.

Oracle (карточка + Figma 13989-310291 / 13989-311232 / 13989-309147 + коммит 0153a8d3d,
исправление приёмки 9cd51343b):
  - блок «Цветовая палитра» («Цвета:») перенесён наверх основной части настроек стиля;
  - в списке «Стили» первой идёт «Цветовая палитра»
    (``GlobalSettingsMenu.getVariants()`` = ``[GENERAL, TITLE, MAIN, LIST, TABLE, CHART]``);
  - дополнительные опции текста (межстрочный/межбуквенный интервал, поля) доступны для всех
    текстовых видов — «Заголовок», «Основной текст», «Маркированный список»;
  - таблицы и диаграммы исключены из глобальных опций полей и интервалов;
  - свотчи блока «Акцентные цвета:» идут в порядке ``accent1..accent6``: дефект приёмки был
    ``accent4,5,6,1,2,3`` (сравнение с палитрой презентации), исправление — 9cd51343b.

Настройки стиля открываются реальными действиями пользователя: «Настройки» на панели
редактора → «Настройки стиля»; страница — ``.setting-page``.
"""

import re

import allure
import pytest
from playwright.sync_api import Page, expect

from config.settings import VALID_EMAIL, VALID_PASSWORD
from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
)
from tests.ui.helpers.editor_entry import login

SLOW = 90_000
SPACING_MARKERS = ("Межстрочный интервал", "Межбуквенный интервал", "Левое поле", "Правое поле")
ACCENT_KEYS = ("accent1", "accent2", "accent3", "accent4", "accent5", "accent6")
LEGACY_ACCENT_INDEXES = (3, 4, 5, 0, 1, 2)
STYLE_MENU = (
    ("Заголовок", True),
    ("Основной текст", True),
    ("Маркированный список", True),
    ("Диаграмма", False),
)

_SWATCHES_JS = """() => {
  const hex = (el) => {
    const m = getComputedStyle(el).backgroundColor.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/i);
    return m ? '#' + [1, 2, 3].map((i) => (+m[i]).toString(16).padStart(2, '0')).join('') : null;
  };
  const label = Array.from(document.querySelectorAll('.setting-page [class*="colors_section_label"]'))
    .find((el) => (el.textContent || '').trim() === 'Акцентные цвета:');
  if (!label) return null;
  const container = label.parentElement.querySelector('[class*="colorSpotContainer"]');
  if (!container) return null;
  return Array.from(container.querySelectorAll('[class*="spot-"]'))
    .map((el) => ({ title: el.getAttribute('title'), hex: hex(el) }));
}"""

_OPTION_TITLES_JS = """() => Array.from(document.querySelectorAll('[class*="option"], [role="option"], [class*="Option"]'))
  .filter((el) => el.offsetParent !== null)
  .map((el) => el.getAttribute('title') || (el.textContent || '').trim())
  .filter((value) => value)"""


def _open_style_settings(page: Page, ui_base_url: str, presentation_id: int):
    failures, console = open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")
    expect(page.locator("#initial-loader")).to_be_hidden(timeout=SLOW)
    settings = page.locator('[data-modal-type="settings"]')
    expect(settings).to_have_count(1, timeout=SLOW)
    settings.click()
    page.mouse.move(5, 5)
    expect(page.locator("div.tooltip-box").filter(has_text="Настройки")).to_be_hidden(timeout=SLOW)
    page.get_by_text("Настройки стиля", exact=True).filter(visible=True).click()
    expect(page.locator(".setting-page")).to_be_visible(timeout=SLOW)
    expect(page.locator(".setting-page").get_by_text("Стили", exact=True)).to_be_visible(timeout=SLOW)
    return failures, console


def _style_options_text(page: Page) -> str:
    """Нормализованный текст панели опций стиля; блок «Дополнительные опции» раскрыт, если он есть."""
    panel = page.locator(".setting-page .menu-section-setting-page").first
    expect(panel).to_be_visible(timeout=SLOW)

    def normalized() -> str:
        return re.sub(r"\s+", " ", panel.inner_text())

    text = normalized()
    if not any(marker in text for marker in SPACING_MARKERS) and "Верхний регистр" not in text:
        expanded = page.evaluate(
            """() => {
              const button = document.querySelector(
                '.menu-section-setting-page [title="Дополнительные опции"] > div:first-child button');
              if (!button) return false;
              button.click();
              return true;
            }"""
        )
        if expanded:
            page.wait_for_timeout(1_200)
            text = normalized()
    return text


def _select_style(page: Page, label: str) -> None:
    trigger = page.locator('[title="Стили"] [class*="selectTrigger"]').first
    trigger.click()
    option = page.get_by_title(label, exact=True).last
    expect(option).to_be_visible(timeout=SLOW)
    option.click()
    expect(trigger).to_contain_text(label, timeout=SLOW)
    page.wait_for_timeout(2_000)


@allure.feature("Editor global settings")
@allure.story("порядок настроек стиля — «Цветовая палитра» первой")
@pytest.mark.ui
def test_palette_block_is_first_in_settings(browser, ui_base_url, api_client, auth_token):
    """STYLE-ORDER-01/02: палитра наверху основной части и первой в списке «Стили»."""
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1680, "height": 950})
    page = context.new_page()
    try:
        login(page, ui_base_url, email=VALID_EMAIL, password=VALID_PASSWORD)
        _open_style_settings(page, ui_base_url, presentation_id)

        labels = page.evaluate(
            "() => Array.from(document.querySelectorAll('.setting-page [class*=\"colors_section_label\"]'))"
            ".map((el) => el.textContent.trim())"
        )
        assert labels and labels[0] == "Основные цвета:", f"блок цветов не первый в настройках: {labels}"
        assert "Акцентные цвета:" in labels, f"нет блока «Акцентные цвета:»: {labels}"

        expect(page.locator('[title="Стили"]')).to_contain_text("Цветовая палитра", timeout=SLOW)

        page.locator('[title="Стили"] [class*="selectTrigger"]').first.click()
        options = [title for title in page.evaluate(_OPTION_TITLES_JS) if title in
                   ("Цветовая палитра", "Заголовок", "Основной текст", "Маркированный список", "Таблица", "Диаграмма")]
        page.keyboard.press("Escape")
        assert options, "список «Стили» не содержит ожидаемых стилей"
        assert options[0] == "Цветовая палитра", f"«Цветовая палитра» не первая в списке «Стили»: {options}"
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id)


@allure.feature("Editor global settings")
@allure.story("дополнительные опции текста для всех текстовых видов")
@pytest.mark.ui
@pytest.mark.parametrize("menu_item,expect_spacing", STYLE_MENU, ids=[item for item, _ in STYLE_MENU])
def test_text_spacing_options_per_style_kind(browser, ui_base_url, api_client, auth_token, menu_item, expect_spacing):
    """STYLE-ORDER-03/04: интервалы/поля есть у текстовых стилей и нет у диаграммы."""
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1680, "height": 950})
    page = context.new_page()
    try:
        login(page, ui_base_url, email=VALID_EMAIL, password=VALID_PASSWORD)
        _open_style_settings(page, ui_base_url, presentation_id)
        _select_style(page, menu_item)
        panel_text = _style_options_text(page)
        assert "Цвет" in panel_text, f"панель опций не отрисована для «{menu_item}»: {panel_text[:400]}"
        for marker in SPACING_MARKERS:
            if expect_spacing:
                assert marker in panel_text, f"нет опции «{marker}» у «{menu_item}»: {panel_text[:400]}"
            else:
                assert marker not in panel_text, f"опция «{marker}» не должна быть у «{menu_item}»"
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id)


@allure.feature("Editor global settings")
@allure.story("порядок акцентных цветов соответствует нумерации палитры")
@pytest.mark.ui
def test_accent_color_swatches_follow_palette_order(browser, ui_base_url, api_client, auth_token):
    """STYLE-ORDER-05: свотчи «Акцентные цвета:» идут accent1..accent6, а не 4,5,6,1,2,3."""
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1680, "height": 950})
    page = context.new_page()
    try:
        login(page, ui_base_url, email=VALID_EMAIL, password=VALID_PASSWORD)
        _open_style_settings(page, ui_base_url, presentation_id)
        expect(
            page.locator('.setting-page [class*="colors_section_label"]').filter(has_text="Акцентные цвета:")
        ).to_be_visible(timeout=SLOW)
        swatches = page.evaluate(_SWATCHES_JS)
        assert swatches, "не найден блок свотчей «Акцентные цвета:»"
        colors = get_presentation_json(api_client, auth_token, presentation_id)["colors"]
        expected = [str(colors[key]).lower() for key in ACCENT_KEYS]
        actual = [str(item["hex"]).lower() for item in swatches]
        assert actual == expected, f"порядок свотчей {actual} не совпадает с accent1..accent6 {expected}"
        legacy = [expected[index] for index in LEGACY_ACCENT_INDEXES]
        assert actual != legacy, "порядок свотчей остался легаси accent4,accent5,accent6,accent1,accent2,accent3"
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id)
