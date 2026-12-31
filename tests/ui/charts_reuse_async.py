"""Асинхронные UI-операции Charts → Python; без native Office и скрытых mutation."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from decimal import Decimal
import re
import time

from playwright.async_api import Page, expect

from utils.test_layer_contracts import ExpectedStageDefect

from utils.charts_reuse_contracts import (
    assert_bar_data_preserved, assert_data_layout, assert_dom_spreadsheet,
    assert_label_edit, assert_only_table_fill_changed, assert_single_value_edit,
    assert_table_fill_state, bar_sheet_matrix,
    chart_data, chart_data_layout, chart_items,
    table_fill_matches, table_text_matrix, transpose_matrix,
)


class PersistedStateTimeout(AssertionError):
    """Серверная модель не достигла ожидаемого состояния за отведённое время."""


class ChartTableFillNotPersisted(ExpectedStageDefect):
    """BUG-CHART-TABLE-FILL-PERSISTENCE: сброс настройки подтверждён моделью и UI."""


class ChartTableFillUndoNotApplied(ExpectedStageDefect):
    """BUG-CHART-TABLE-FILL-UNDO: единственная операция отменена, UI не восстановлен."""


async def open_editor(page: Page, url: str) -> None:
    response = await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    assert response and response.status == 200, (
        f"goto вернул status={response.status if response else None} url={url}"
    )
    await page.locator("#initial-loader").wait_for(state="hidden")
    await expect(page.locator("#editorLayer")).to_be_visible()


async def persisted(read_snapshot, predicate, timeout: float = 30) -> dict:
    """Ожидание конкретного сохранённого состояния без блокировки event loop."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        snapshot = await read_snapshot()
        if predicate(snapshot):
            return snapshot
        await asyncio.sleep(0.2)
    raise PersistedStateTimeout("Сохранённая модель не достигла ожидаемого состояния")


async def save_reopen(
    page: Page, url: str, read_snapshot, predicate, *,
    observe_target_save: bool = False, autosave_timeout: float = 90,
) -> dict:
    """Независимый read-back и UI-открытие; целевой сетевой waiter — opt-in.

    useInteractivity.ts откладывает серверное сохранение на 6 секунд покоя;
    useEffectSlideList.ts сериализует очередь, ожидая предыдущий save и снимки.
    Поэтому opt-in отдельно ждёт целевой mode=set/requestfinished, а затем
    выполняет прежний строгий API-предикат. Критерий данных не ослабляется.
    """
    if not observe_target_save:
        await page.locator("#editorLayer").click(position={"x": 15, "y": 15})
    else:
        from urllib.parse import parse_qs, urlsplit
        from utils.charts_autosave_observer import ChartAutosaveObserver

        ids = parse_qs(urlsplit(url).query).get("presentation_id", [])
        if len(ids) != 1 or not ids[0].isdecimal() or int(ids[0]) <= 0:
            raise ValueError("Нужен однозначный ID собственной презентации в URL")
        initial = await read_snapshot()
        if predicate(initial):
            await open_editor(page, url)
            return initial
        async with ChartAutosaveObserver(page, int(ids[0]), predicate) as observer:
            await page.locator("#editorLayer").click(position={"x": 15, "y": 15})
            receipt = await observer.wait(timeout=autosave_timeout)
            assert (
                receipt["status"] == 200
                and receipt["response_finished"]
                and not receipt["request_failed"]
            ), "Целевой запрос сохранения не завершён с HTTP 200"
    snapshot = await persisted(read_snapshot, predicate)
    await open_editor(page, url)
    return snapshot


async def create_bar(page: Page, read_snapshot) -> dict:
    await page.locator('[data-modal-type="chart"]').click()
    await page.get_by_text("Гистограммы", exact=True).click()
    await page.get_by_text("С накоплением", exact=True).click()
    await page.get_by_test_id("chart-button").first.click()
    payload = await persisted(read_snapshot, lambda p: len(chart_items(p, "bar")) == 1)
    item, = chart_items(payload, "bar")
    await expect(page.locator(
        f'#editorLayer #item_parent[data-id="{item["id"]}"] canvas'
    )).to_be_visible()
    return item


async def chart_value_case(page: Page, url: str, read_snapshot, value: int | float) -> None:
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    before = deepcopy(chart_data(item))
    parent = page.locator(f'#editorLayer #item_parent[data-id="{item["id"]}"]')
    canvas = parent.locator("canvas")
    before_pixels = await canvas.evaluate("canvas => canvas.toDataURL()")
    await parent.click()
    await page.get_by_text("Данные", exact=True).click()
    row = page.get_by_role("row").filter(has_text=str(before["datasets"][0]["label"]))
    await expect(row).to_have_count(1)
    cell = row.get_by_role("cell").nth(2)
    await cell.dblclick()
    await page.keyboard.press("ControlOrMeta+A")
    await page.keyboard.insert_text(format(Decimal(str(value)), "f"))
    await page.keyboard.press("Enter")
    await expect(cell).not_to_be_empty()
    if before["datasets"][0]["values"][0] != value:
        await page.wait_for_function(
            "({id, before}) => { const c = document.querySelector('#editorLayer #item_parent[data-id=\"' + id + '\"] canvas'); return !!c && c.toDataURL() !== before; }",
            arg={"id": item["id"], "before": before_pixels},
        )

    def saved(payload):
        items = chart_items(payload, "bar")
        return len(items) == 1 and chart_data(items[0])["datasets"][0]["values"][0] == value

    snapshot = await save_reopen(page, url, read_snapshot, saved)
    after, = chart_items(snapshot, "bar")
    assert_single_value_edit(before, chart_data(after), value)
    again, = chart_items(await read_snapshot(), "bar")
    assert_single_value_edit(before, chart_data(again), value)
    await parent.click()
    await page.get_by_text("Данные", exact=True).click()
    # UI read-back дополнительно к серверному JSON; без вызова контроллера приложения.
    text = await row.get_by_role("cell").nth(2).inner_text()
    assert float(text.replace("\u00a0", "").replace(" ", "").replace(",", ".")) == value


async def table_compression_case(page: Page, url: str, read_snapshot) -> None:
    await open_editor(page, url)
    await page.locator('[data-modal-type="table"]').click()
    target = page.locator(
        '[class*="cell_peaker"]:not([class*="box_cell_peaker"])'
    ).nth(11)  # строка 2, столбец 2 -> метка "2,2" -> 2x2
    # TablePopover: onMouseOver -> tableSizeHandler -> setSelectedCells;
    # onMouseUp -> addTableHandler читает selectedCells и выходит при пустом размере.
    # Без подтверждённого hover click не создаёт объект (проверено в Chrome).
    await target.hover()
    await expect(page.get_by_text("Вставить таблицу 2x2")).to_be_visible()
    await target.click()
    table = page.locator('#editorLayer [class*="table_container"]')
    # Сначала доказываем появление DOM таблицы; серверный readback — позже через persisted.
    await expect(table).to_have_count(1)
    # Вставленный объект покрыт оболочкой ChartParent, перехватывающей клик по ячейке;
    # штатный dblclick по item переводит его в режим редактирования таблицы.
    parent = page.locator('#editorLayer #item_parent').first
    await expect(parent).to_be_visible()
    await parent.dblclick()
    await expect(table.locator('[data-cell="0-0"]')).to_be_visible()
    expected = [["Левая", "Правая"], ["17", "-5"]]
    for r, row in enumerate(expected):
        for c, value in enumerate(row):
            cell = table.locator(f'[data-cell="{r}-{c}"]').first
            await cell.click()
            await cell.dblclick()
            await page.wait_for_function(
                "() => { const a=document.activeElement; return !!a && (a.isContentEditable || a.tagName === 'TEXTAREA' || a.tagName === 'INPUT'); }"
            )
            await page.keyboard.press("ControlOrMeta+A")
            await page.keyboard.insert_text(value)
            await page.keyboard.press("Escape")
    payload = await persisted(
        read_snapshot,
        lambda p: len(chart_items(p, "table")) == 1
        and table_text_matrix(chart_items(p, "table")[0]) == expected,
    )
    item, = chart_items(payload, "table")
    await table.locator('[data-cell="0-0"]').first.click()
    handle = page.locator('#resizer[class*="resize_right"]:visible')
    await expect(handle).to_have_count(1)
    box = await handle.bounding_box()
    assert box
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    try:
        await page.mouse.move(max(20, x - 500), y, steps=10)
    finally:
        await page.mouse.up()

    def saved(p):
        items = chart_items(p, "table")
        return len(items) == 1 and items[0]["width"] < item["width"] and table_text_matrix(items[0]) == expected

    await save_reopen(page, url, read_snapshot, saved)
    for r, row in enumerate(expected):
        for c, value in enumerate(row):
            cell = table.locator(f'[data-cell="{r}-{c}"]').first
            await expect(cell).to_be_visible()
            await expect(cell).to_contain_text(value)
            bounds = await cell.bounding_box()
            assert bounds and bounds["width"] > 0 and bounds["height"] > 0


TABLE_FILL_TOGGLE_NAME = re.compile(r"заливку из таблицы")
TABLE_FILL_TEXT = {
    True: "Не использовать заливку из таблицы",   # aria-pressed="true"
    False: "Использовать заливку из таблицы",      # aria-pressed="false"
}


async def open_chart_data_tab(page: Page, item_id: str) -> None:
    """Только таблица данных диаграммы; не путать с самостоятельной таблицей."""
    parent = page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')
    await parent.click()
    await page.get_by_text("Данные", exact=True).click()
    await expect(page.get_by_text("Транспонировать данные", exact=True)).to_be_visible()


async def table_fill_toggle(page: Page):
    toggle = page.get_by_role("button", name=TABLE_FILL_TOGGLE_NAME)
    await expect(toggle).to_have_count(1)
    return toggle


async def read_table_fill_ui(toggle) -> bool:
    pressed = await toggle.get_attribute("aria-pressed")
    assert pressed in ("true", "false"), f"Неожиданное aria-pressed: {pressed!r}"
    await expect(toggle).to_have_text(TABLE_FILL_TEXT[pressed == "true"])
    return pressed == "true"


def _bar_item(payload: dict) -> dict:
    items = chart_items(payload, "bar")
    assert len(items) == 1, f"Ожидалась одна bar-диаграмма, найдено {len(items)}"
    return items[0]


def _table_fill_predicate(expected: bool):
    def predicate(payload):
        items = chart_items(payload, "bar")
        return len(items) == 1 and table_fill_matches(items[0], expected)
    return predicate


async def table_fill_toggle_case(page: Page, url: str, read_snapshot) -> None:
    """bar → toggle → сохранить ИЗМЕНЁННОЕ состояние → вернуть и сохранить исходное."""
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    before = deepcopy(chart_data(item))  # baseline снят ДО любого toggle
    await open_chart_data_tab(page, item_id)
    toggle = await table_fill_toggle(page)
    initial = await read_table_fill_ui(toggle)
    flipped = not initial

    # 1. Изменённое состояние сохраняем первым: no-op не прошёл бы persistence.
    # До явного save серверный readback НЕ отражает toggle (проверено в Chrome):
    # oracle здесь — UI-состояние, а сохранённая модель проверяется после save.
    await toggle.click()
    await expect(toggle).to_have_attribute("aria-pressed", str(flipped).lower())
    await expect(toggle).to_have_text(TABLE_FILL_TEXT[flipped])
    try:
        await save_reopen(page, url, read_snapshot, _table_fill_predicate(flipped))
    except PersistedStateTimeout as error:
        # Только подтверждённая сигнатура известного дефекта; остальные сбои — FAIL.
        snapshot = await read_snapshot()
        saved_item = _bar_item(snapshot)
        await open_editor(page, url)
        await open_chart_data_tab(page, item_id)
        reopened = await read_table_fill_ui(await table_fill_toggle(page))
        if (not initial and reopened is False
                and chart_data(saved_item).get("contexts", {}).get("theme") == {}):
            raise ChartTableFillNotPersisted(
                "BUG-CHART-TABLE-FILL-PERSISTENCE: после успешного save тема пуста, UI снова false"
            ) from error
        raise
    changed = chart_data(_bar_item(await read_snapshot()))
    assert_only_table_fill_changed(before, changed, flipped)
    await open_chart_data_tab(page, item_id)
    toggle = await table_fill_toggle(page)
    assert await read_table_fill_ui(toggle) is flipped

    # 2. Отдельно возвращаем исходное состояние и сохраняем ещё раз.
    await toggle.click()
    await expect(toggle).to_have_attribute("aria-pressed", str(initial).lower())
    await expect(toggle).to_have_text(TABLE_FILL_TEXT[initial])
    await save_reopen(page, url, read_snapshot, _table_fill_predicate(initial))
    restored = chart_data(_bar_item(await read_snapshot()))
    assert_only_table_fill_changed(changed, restored, initial)
    await open_chart_data_tab(page, item_id)
    assert await read_table_fill_ui(await table_fill_toggle(page)) is initial
    assert_table_fill_state(_bar_item(await read_snapshot()), initial, before=before)


async def _named_spreadsheet_cell(page: Page, text: str):
    """Ячейка Data-grid с ТОЧНО требуемым текстом.

    column0 в jspreadsheet — служебный номер строки; имя ряда/категории лежит
    в column1+ и находится по тексту, а не по индексу (не редактируем row-index).
    """
    cell = page.get_by_role("cell").filter(has_text=text).first
    await expect(cell).to_have_text(text)
    await expect(cell).to_be_visible()
    return cell


async def _edit_cell_text(page: Page, cell, value: str) -> None:
    """Штатное редактирование ячейки: dblclick → Ctrl+A → insert_text → Enter."""
    await cell.dblclick()
    await page.keyboard.press("ControlOrMeta+A")
    await page.keyboard.insert_text(value)
    await page.keyboard.press("Enter")


async def label_edit_case(page: Page, url: str, read_snapshot) -> None:
    """Переименовать один ряд и одну категорию через Data-grid, сохранить/reopen.

    Реальная схема: datasets[].label (имя ряда) и dataLabels[] (имя категории).
    Оба новых значения — разные русскоязычные строки; oracle проверяет ровно
    два изменения и сохранение всех чисел и посторонних labels.
    """
    new_dataset_label = "ПродажиПлановые"
    new_category_label = "ФевральТекущий"
    dataset_index = 0
    category_index = 0

    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    before = deepcopy(chart_data(item))
    old_dataset_label = before["datasets"][dataset_index]["label"]
    old_category_label = before["dataLabels"][category_index]
    assert new_dataset_label != old_dataset_label
    assert new_category_label != old_category_label

    await open_chart_data_tab(page, item_id)
    # Имя ряда и имя категории — по точному тексту (column0 = служебный номер).
    series_cell = await _named_spreadsheet_cell(page, old_dataset_label)
    await _edit_cell_text(page, series_cell, new_dataset_label)
    category_cell = await _named_spreadsheet_cell(page, old_category_label)
    await _edit_cell_text(page, category_cell, new_category_label)

    def saved(payload):
        items = chart_items(payload, "bar")
        if len(items) != 1:
            return False
        data = chart_data(items[0])
        return (
            data["datasets"][dataset_index]["label"] == new_dataset_label
            and data["dataLabels"][category_index] == new_category_label
        )

    snapshot = await save_reopen(page, url, read_snapshot, saved)
    after = chart_data(_bar_item(snapshot))
    assert_label_edit(
        before, after,
        dataset_index=dataset_index, category_index=category_index,
        new_dataset_label=new_dataset_label, new_category_label=new_category_label,
    )
    again = chart_data(_bar_item(await read_snapshot()))
    assert_label_edit(
        before, again,
        dataset_index=dataset_index, category_index=category_index,
        new_dataset_label=new_dataset_label, new_category_label=new_category_label,
    )
    # UI read-back после reopen: обе новые подписи видны в Data-grid.
    await open_chart_data_tab(page, item_id)
    await expect(page.get_by_role("cell").filter(has_text=new_dataset_label)).to_have_count(1)
    await expect(page.get_by_role("cell").filter(has_text=new_category_label)).to_have_count(1)


async def _spreadsheet_records(page: Page) -> list[dict]:
    """Все data-ячейки jspreadsheet с координатами и видимым текстом.

    Подтверждённый контракт jspreadsheet-ce: data-ячейки несут data-x/data-y,
    служебный номер строки — td.jss_row (без data-x), буквенная шапка — в thead.
    """
    worksheet = page.locator(".jss_worksheet")
    await expect(worksheet).to_be_visible()
    return await worksheet.locator("td[data-x][data-y]").evaluate_all(
        "els => els.map(e => ({x: +e.getAttribute('data-x'), "
        "y: +e.getAttribute('data-y'), text: e.innerText.trim()}))"
    )



async def read_spreadsheet_matrix(
    page: Page, expected: list[list[str]], *, timeout: float = 10.0,
) -> tuple[list[list[str]], list[dict]]:
    """Чтение DOM Data-grid в границах ожидаемой матрицы.

    Читает строго rows=len(expected), cols=len(expected[0]) по координатам;
    отдельно возвращает непустые ячейки вне границ (padding). Ограниченный
    polling ждёт обновление React после смены layout, без бесконечного цикла.
    """
    height, width = len(expected), len(expected[0])
    deadline = time.monotonic() + timeout
    while True:
        records = await _spreadsheet_records(page)
        by_coord = {
            (record["x"], record["y"]): record["text"].replace("\u200b", "").strip()
            for record in records
        }
        matrix = [
            [by_coord.get((x, y), "<ОТСУТСТВУЕТ>") for x in range(width)]
            for y in range(height)
        ]
        outside = [
            {"x": record["x"], "y": record["y"], "text": record["text"]}
            for record in records
            if not (record["x"] < width and record["y"] < height)
            and record["text"].replace("\u200b", "").strip()
        ]
        if matrix == expected:
            return matrix, outside
        if time.monotonic() >= deadline:
            return matrix, outside
        await page.wait_for_timeout(200)


async def transpose_case(page: Page, url: str, read_snapshot) -> None:
    """Sheet-transpose: DOM-матрица меняется и возвращается, bar-модель сохранена.

    'Транспонировать данные' = transpose_sheet: транспонирует spreadsheet-матрицу
    и переключает contexts.data.layout; НЕ путать с 'Транспонировать диаграмму'
    (transpose_chart — только layout, роли series/categories меняются).
    Ожидаемая матрица строится из datasets/dataLabels отдельно от DOM.
    """
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    original_item = deepcopy(item)
    before = deepcopy(chart_data(item))
    expected = bar_sheet_matrix(original_item)
    expected_once = transpose_matrix(expected)

    await open_chart_data_tab(page, item_id)
    actual, outside = await read_spreadsheet_matrix(page, expected)
    assert_dom_spreadsheet(actual, expected)
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    await page.get_by_text("Транспонировать данные", exact=True).click()
    actual, outside = await read_spreadsheet_matrix(page, expected_once)
    assert_dom_spreadsheet(actual, expected_once)
    assert not outside, f"Непустые данные вне области после транспонирования: {outside}"

    def once(payload):
        items = chart_items(payload, "bar")
        return len(items) == 1 and chart_data_layout(items[0]) != chart_data_layout(original_item)

    snapshot = await save_reopen(page, url, read_snapshot, once)
    transposed = _bar_item(snapshot)
    assert_bar_data_preserved(before, chart_data(transposed))
    assert_data_layout(original_item, transposed, changed=True)

    # Обратное транспонирование возвращает исходную DOM-матрицу и layout.
    await open_chart_data_tab(page, item_id)
    actual, outside = await read_spreadsheet_matrix(page, expected_once)
    assert_dom_spreadsheet(actual, expected_once)
    assert not outside, f"Непустые данные вне области после reopen: {outside}"
    await page.get_by_text("Транспонировать данные", exact=True).click()
    actual, outside = await read_spreadsheet_matrix(page, expected)
    assert_dom_spreadsheet(actual, expected)
    assert not outside, f"Непустые данные вне области после обратной транспозиции: {outside}"

    def twice(payload):
        items = chart_items(payload, "bar")
        return len(items) == 1 and chart_data_layout(items[0]) == chart_data_layout(original_item)

    snapshot2 = await save_reopen(page, url, read_snapshot, twice)
    restored = _bar_item(snapshot2)
    assert_bar_data_preserved(before, chart_data(restored))
    assert_data_layout(original_item, restored, changed=False)
    await open_chart_data_tab(page, item_id)
    actual, outside = await read_spreadsheet_matrix(page, expected)
    assert_dom_spreadsheet(actual, expected)
    assert not outside, f"Непустые данные вне области после обратного reopen: {outside}"


async def table_fill_undo_redo_case(page: Page, url: str, read_snapshot) -> None:
    """Отдельная история переключателя; сохранение покрыто known_issues-сценарием."""
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    # Сохранение/открытие отделяет создание диаграммы от исследуемого Undo.
    await save_reopen(page, url, read_snapshot,
                      lambda p: len(chart_items(p, "bar")) == 1)
    await open_chart_data_tab(page, item_id)
    undo = page.get_by_role("button", name="Undo action", exact=True)
    await expect(undo).to_be_disabled()
    toggle = await table_fill_toggle(page)
    initial = await read_table_fill_ui(toggle)
    flipped = not initial
    await toggle.click()
    await expect(toggle).to_have_attribute("aria-pressed", str(flipped).lower())
    await expect(undo).to_be_enabled()
    await undo.click()
    # Начальный стек был пуст: этим доказываем отмену единственной операции.
    await expect(undo).to_be_disabled()
    redo = page.get_by_role("button", name="Redo action", exact=True)
    await expect(redo).to_be_enabled()
    await open_chart_data_tab(page, item_id)
    undone = await table_fill_toggle(page)
    if await read_table_fill_ui(undone) is not initial:
        raise ChartTableFillUndoNotApplied(
            "BUG-CHART-TABLE-FILL-UNDO: Undo выключен, Redo включён, состояние заливки не восстановлено"
        )
    redo = page.get_by_role("button", name="Redo action", exact=True)
    await expect(redo).to_be_enabled()
    await redo.click()
    await open_chart_data_tab(page, item_id)
    redone = await table_fill_toggle(page)
    await expect(redone).to_have_attribute("aria-pressed", str(flipped).lower())
    await expect(redone).to_have_text(TABLE_FILL_TEXT[flipped])
