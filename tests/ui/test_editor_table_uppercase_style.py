"""Регистр текста в настройках стиля (задача 28986).

Oracle (критерий приёмки карточки 28986): «Настройки регистра текста таблицы не
должен применяться к настройкам стиля списка».

Контекст дефекта (исходники кандидата `t_28986` @ `5b32de6b`):
- `src/components/GlobalSettings/GlobalSettingsView.jsx`: превью списка вложено в
  `<table style={globalTableFontStyle}>`, а `globalListFontStyle.textTransform`
  в базовой версии равнялся `undefined` → элементы списка наследовали `uppercase`
  от таблицы (CSS-наследование `text-transform`);
- в кандидате `globalListFontStyle.textTransform` = `... isUppercase ? 'uppercase' : 'none'`,
  то есть наследование явно разорвано.

Сценарий проверки:
1. открыть настройки стиля из редактора;
2. выбрать стиль «Таблица», раскрыть «Дополнительные опции», включить «Верхний регистр»;
3. убедиться, что ячейки превью таблицы стали прописными, а элементы превью списка —
   нет (computed `text-transform: none` и неизменённый видимый текст);
4. убедиться, что переключатель регистра стиля «Список» остался выключенным.

Контроль (второй тест): включение регистра для стиля «Список» не меняет стиль таблицы.
"""
from __future__ import annotations


import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
)
from tests.ui.helpers.editor_entry import login, open_presentation

pytestmark = [
    pytest.mark.ui,
    pytest.mark.stage_delta,
]

STYLE_TABLE_LABEL = "Пример таблицы:"
STYLE_LIST_LABEL = "Пример списка:"
EXTRA_OPTIONS_TITLE = "Дополнительные опции"
UPPERCASE_TOGGLE = "button[aria-label='Uppercase toggle']"
SIDE_MENU = ".menu-section-setting-page"


def _js_click(locator) -> None:
    """Клик через JS: обычный клик перехватывается тултипом в шапке."""
    locator.evaluate("el => el.click()")


def _open_style_settings(page: Page) -> None:
    _js_click(page.locator('[data-modal-type="settings"]').first)
    expect(page.get_by_text("Настройки стиля", exact=True)).to_be_visible(timeout=20_000)
    _js_click(page.get_by_text("Настройки стиля", exact=True).first)
    expect(page.get_by_text(STYLE_LIST_LABEL, exact=True)).to_be_visible(timeout=30_000)
    expect(page.locator(SIDE_MENU)).to_be_visible(timeout=30_000)


def _preview_block(page: Page, label: str):
    return page.get_by_text(label, exact=True).locator("xpath=..")


def _list_items(page: Page):
    return _preview_block(page, STYLE_LIST_LABEL).first.locator("li")


def _table_cells(page: Page):
    return _preview_block(page, STYLE_TABLE_LABEL).first.locator("td")


def _select_style(page: Page, label: str) -> None:
    """Выбор стиля кликом по его превью."""
    _js_click(_preview_block(page, label).first)
    page.wait_for_timeout(1_500)


def _expand_extra_options(page: Page) -> None:
    """Раскрыть секцию «Дополнительные опции» — внутри неё живёт переключатель регистра."""
    dropdown = page.locator(f"div[title='{EXTRA_OPTIONS_TITLE}']")
    expect(dropdown).to_have_count(1, timeout=20_000)
    if not page.locator(UPPERCASE_TOGGLE).count():
        _js_click(dropdown.first.locator("button").first)
        page.wait_for_timeout(1_000)
    expect(page.locator(UPPERCASE_TOGGLE)).to_have_count(1, timeout=20_000)


def _uppercase_toggle(page: Page):
    return page.locator(UPPERCASE_TOGGLE).first


def _set_uppercase(page: Page, enabled: bool) -> None:
    toggle = _uppercase_toggle(page)
    pressed = toggle.get_attribute("aria-pressed")
    if (pressed == "true") != enabled:
        _js_click(toggle)
        page.wait_for_timeout(1_000)
    expect(_uppercase_toggle(page)).to_have_attribute("aria-pressed", "true" if enabled else "false")


def _text_transform(locator) -> str:
    return locator.evaluate("el => getComputedStyle(el).textTransform")


def _cancel_settings(page: Page) -> None:
    """Выйти из настроек без сохранения — состояние возвращается к исходному."""
    try:
        _js_click(page.get_by_text("Отмена", exact=True).first)
        page.wait_for_timeout(500)
    except Exception:  # pragma: no cover - выход из настроек не критичен для проверки
        pass


@allure.feature("Редактор")
@allure.story("настройки регистра стиля таблицы не применяются к стилю списка")
def test_table_uppercase_does_not_change_list_style(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _open_style_settings(page)

        list_items = _list_items(page)
        table_cells = _table_cells(page)
        expect(list_items).to_have_count(3, timeout=20_000)
        expect(table_cells).to_have_count(9, timeout=20_000)
        original_list_text = list_items.first.inner_text()
        original_cell_text = table_cells.first.inner_text()

        _select_style(page, STYLE_TABLE_LABEL)
        _expand_extra_options(page)
        _set_uppercase(page, True)

        # таблица переходит в верхний регистр
        assert _text_transform(table_cells.first) == "uppercase"
        assert table_cells.first.inner_text() == original_cell_text.upper()

        # список не должен перейти в верхний регистр вместе с таблицей
        assert _text_transform(list_items.first) == "none"
        assert list_items.first.inner_text() == original_list_text

        # переключатель регистра стиля «Список» остаётся выключенным
        _select_style(page, STYLE_LIST_LABEL)
        _expand_extra_options(page)
        assert _uppercase_toggle(page).get_attribute("aria-pressed") == "false"
    finally:
        _cancel_settings(page)
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("настройки регистра стиля списка не применяются к стилю таблицы")
def test_list_uppercase_does_not_change_table_style(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _open_style_settings(page)

        list_items = _list_items(page)
        table_cells = _table_cells(page)
        original_list_text = list_items.first.inner_text()
        original_cell_text = table_cells.first.inner_text()

        _select_style(page, STYLE_LIST_LABEL)
        _expand_extra_options(page)
        _set_uppercase(page, True)

        assert _text_transform(list_items.first) == "uppercase"
        assert list_items.first.inner_text() == original_list_text.upper()

        assert _text_transform(table_cells.first) == "none"
        assert table_cells.first.inner_text() == original_cell_text
    finally:
        _cancel_settings(page)
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)
