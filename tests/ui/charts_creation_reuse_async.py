"""Слот E: создание bar через штатный UI в четырёх направлениях + отмена.

Операции только пользовательские: выбор типа/подтипа, клик по кнопке направления
data-testid='chart-button' и outside-close поповера. Направление проверяется
независимым oracle по сохранённой API-модели и после повторного открытия UI.
Своя копия save_reopen/export не заводится — используется базовый helper.
"""
from __future__ import annotations

from playwright.async_api import Page, expect

from tests.ui.charts_reuse_async import (
    create_bar, open_editor, persisted, save_reopen,
)
from utils.charts_creation_reuse_contracts import (
    assert_created_direction, assert_no_chart_created, expected_direction,
)
from utils.charts_reuse_contracts import chart_data, chart_items


async def _open_bar_popover(page: Page) -> None:
    await page.locator('[data-modal-type="chart"]').click()
    await page.get_by_text("Гистограммы", exact=True).click()
    await page.get_by_text("С накоплением", exact=True).click()
    await expect(page.get_by_test_id("chart-button")).to_have_count(4)


async def create_bar_direction_case(
    page: Page, url: str, read_snapshot, button_index: int,
) -> None:
    """Выбрать направление кнопкой, сохранить, проверить модель и reopen."""
    await open_editor(page, url)
    await _open_bar_popover(page)
    await page.get_by_test_id("chart-button").nth(button_index).click()

    direction = expected_direction(button_index)

    def created(payload):
        items = chart_items(payload, "bar")
        if len(items) != 1:
            return False
        try:
            options = chart_data(items[0])["chartOptions"]
        except (AssertionError, KeyError, TypeError):
            return False
        return options.get("direction") == direction

    await persisted(read_snapshot, created)
    await expect(page.locator('#editorLayer #item_parent[data-type="chart"] canvas')).to_be_visible()

    # Целевое сохранение: базовый waiter дождётся mode=set с нужным направлением,
    # затем строгий API-предикат и повторное открытие UI.
    snapshot = await save_reopen(
        page, url, read_snapshot, created, observe_target_save=True,
    )
    assert_created_direction(snapshot, button_index)
    await expect(page.locator('#editorLayer #item_parent[data-type="chart"] canvas')).to_be_visible()


async def cancel_bar_creation_case(page: Page, url: str, read_snapshot) -> None:
    """Штатно закрыть поповер кликом вне него; диаграмма не создаётся."""
    await open_editor(page, url)
    before = await read_snapshot()
    assert_no_chart_created(before)

    await _open_bar_popover(page)
    # Реальный outside-close: onOutClick слушает mousedown на document, Esc не используется.
    await page.locator("#editorLayer").click(position={"x": 15, "y": 15})
    await expect(page.get_by_test_id("chart-button")).to_have_count(0)

    after = await read_snapshot()
    assert_no_chart_created(after)

    await open_editor(page, url)
    reopened = await read_snapshot()
    assert_no_chart_created(reopened)
