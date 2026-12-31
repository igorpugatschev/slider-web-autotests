"""Слот D: UI-only сценарии данных/структуры bar.

Краткая модель ожидаемых матриц (не product oracle, а основание для DOM-read):
- layout0 Data-grid: строка 0 = ['', *dataLabels], строки 1+ = [series.label, *values].
  Основание: getSpreadsheetCellData (offset 1/1), type 2/3 — label/категория.
- Вставка ряда/категории добавляет одну пустую строку/столбец, которую сценарий
  заполняет отличительными значениями через UI до save/reopen.
- Строка 100% добавляет одну строку в UI, но НЕ новый dataset в сохранённой модели.
- Длинная подпись меняет ровно одну строку/категорию; визуальное обрезание не
  считается потерей данных.
- Очистка числовой ячейки может сериализоваться как пустота или 0; расхождение
  фиксируется typed gap, а не продуктовым FAIL.
- 'Транспонировать диаграмму' сохраняет видимую матрицу, меняет layout и роли
  series/categories; ожидаемая DOM-матрица для layout1 — транспозиция bar_sheet_matrix.
"""
from __future__ import annotations

import hashlib
import json
import time
from urllib.parse import urlsplit

from playwright.async_api import Page, expect

from tests.ui.charts_reuse_async import (
    _edit_cell_text, _named_spreadsheet_cell, _spreadsheet_records,
    create_bar, open_chart_data_tab, open_editor, read_spreadsheet_matrix,
    save_reopen,
)
from utils.charts_data_reuse_contracts import (
    CellClearOracleGap, assert_chart_transpose_semantics, assert_column_inserted,
    assert_long_label, assert_row_inserted, assert_semantic_equal,
    assert_total_row_hidden, assert_total_row_shown, classify_cleared_cell,
    insert_matrix_column, insert_matrix_row, layout_aware_sheet_matrix,
    replace_matrix_column, replace_matrix_row, semantic_projection,
    single_inserted_row, total_row_flag,
)
from utils.charts_reuse_contracts import (
    bar_sheet_matrix, chart_data, chart_data_layout, chart_items,
)


_KNOWN_RESOURCE_ERRORS = (
    "/favicon.ico",
    "/css/frame-composer-vendors.css",
    "/static/cloud/library/1/9358.png",
    "/static/cloud/library/1/9359.png",
)


def _watch_console(page: Page) -> list[str]:
    errors: list[str] = []

    def on_message(message) -> None:
        if message.type != "error":
            return
        # Playwright Python: ConsoleMessage.location — dict/TypedDict, не JS-объект.
        source = (message.location or {}).get("url", "") or message.text
        if any(path in source for path in _KNOWN_RESOURCE_ERRORS):
            return
        errors.append(f"{source}: {message.text}")

    page.on("console", on_message)
    return errors


def _bar_item(payload: dict) -> dict:
    items = chart_items(payload, "bar")
    assert len(items) == 1, f"Ожидалась одна bar-диаграмма, найдено {len(items)}"
    return items[0]


def _grid_cell(page: Page, x: int, y: int):
    return page.locator(f'.jss_worksheet td[data-x="{x}"][data-y="{y}"]')


async def _column_header_menu_action(page: Page, column: int, item_text: str) -> None:
    """Штатное контекстное меню jspreadsheet по заголовку столбца."""
    header = page.locator(f'.jss_worksheet thead td[data-x="{column}"]')
    await expect(header).to_be_visible()
    await header.click(button="right")
    item = page.get_by_text(item_text, exact=True)
    await expect(item).to_have_count(1)
    await expect(item).to_be_visible()
    await item.click()


def _bounded_model(payload: dict) -> dict:
    """Ограниченная проекция последней API-модели с привязкой к ownID."""
    own_id = payload.get("id_pres")
    items = chart_items(payload, "bar")
    if len(items) != 1:
        return {"own_id": own_id, "bar_count": len(items)}
    item = items[0]
    content = chart_data(item)
    return {
        "own_id": own_id,
        "bar_count": 1,
        "layout": chart_data_layout(item),
        "dataLabels": content["dataLabels"][:10],
        "datasets": [
            {"label": row["label"], "values": row["values"][:10]}
            for row in content["datasets"]
        ],
        "useTotalDataRow": total_row_flag(item),
    }


def _set_payload_projection(payload: object) -> dict | None:
    """Безопасная проекция сохранённого payload mode=set: только поля bar-диаграммы."""
    if not isinstance(payload, dict) or payload.get("mode") != "set":
        return None
    api = payload.get("api")
    if not isinstance(api, dict):
        return None
    projection = _bounded_model(api)
    # Проекция запроса дополнительно ограничена собственным ID презентации.
    projection["own_id"] = payload.get("id_pres")
    return projection


def _watch_document_requests(page: Page, observations: dict, key: str) -> None:
    """Наблюдать POST /api/rest_presentation по identity Request, без path-fallback."""
    state = observations.setdefault(key, {"requests": [], "unmatched": 0})
    pending: dict[int, dict] = {}
    uniques: dict[int, tuple] = {}

    def _unique_key(request):
        # Запасной ключ только при доказанной уникальности: method+url+bodydigest+startTime>0.
        method = getattr(request, "method", None)
        url = getattr(request, "url", None)
        start = getattr(request, "start_time", None)
        body = getattr(request, "post_data", "") or ""
        if not method or not url or not isinstance(start, (int, float)) or start <= 0:
            return None
        if isinstance(body, str):
            raw = body.encode()
        elif isinstance(body, bytes):
            raw = body
        else:
            return None
        return (method, url, hashlib.sha256(raw).hexdigest()[:16], float(start))

    def _identity(request):
        ident = id(request)
        if ident in pending:
            return ident
        unique = _unique_key(request)
        if unique is None:
            return None
        matches = [
            candidate for candidate, value in uniques.items()
            if value == unique and candidate in pending
        ]
        # Два одновременных запроса на один path/body не различаются этим ключом:
        # не завершаем ни один из них, а фиксируем UNKNOWN.
        return matches[0] if len(matches) == 1 else None

    def _take(request):
        ident = _identity(request)
        if ident is None:
            state["unmatched"] += 1
            return None
        return pending.pop(ident)

    def on_request(request) -> None:
        path = urlsplit(request.url).path
        if request.method != "POST" or path != "/api/rest_presentation":
            return
        if len(state["requests"]) >= 20:
            return
        mode = None
        projection = None
        try:
            payload = json.loads(request.post_data or "")
            if isinstance(payload, dict):
                mode = payload.get("mode")
                # Сохраняем только проекцию bar-модели; заголовки и тело запроса не попадают в evidence.
                projection = _set_payload_projection(payload)
        except (TypeError, ValueError):
            pass
        entry = {"method": "POST", "path": path, "mode": mode, "status": None}
        if projection is not None:
            entry["set_projection"] = projection
        state["requests"].append(entry)
        ident = id(request)
        pending[ident] = entry
        unique = _unique_key(request)
        if unique is not None:
            uniques[ident] = unique

    def on_response(response) -> None:
        # Response наступает на заголовках: тело ещё может быть не получено.
        ident = _identity(response.request)
        if ident is None:
            state["unmatched"] += 1
            return
        # В witness нужны status/завершение/причина/target projection, но не заголовки.
        pending[ident]["status"] = response.status

    def on_finished(request) -> None:
        entry = _take(request)
        if entry is not None:
            entry["response_finished"] = True

    def on_failed(request) -> None:
        entry = _take(request)
        if entry is not None:
            entry["status"] = -1
            entry["request_failed"] = True
            # request.failure — короткая причина сети/abort, без заголовков и тела.
            entry["failure"] = str(getattr(request, "failure", "") or "")

    page.on("request", on_request)
    page.on("response", on_response)
    page.on("requestfinished", on_finished)
    page.on("requestfailed", on_failed)


def _observed_predicate(predicate, observations: dict, key: str):
    """Сохранить bounded last model и результат data predicate без её ослабления."""
    state = observations.setdefault(key, {})
    predicate_state = state.setdefault("predicate", {"calls": 0})

    def observed(payload) -> bool:
        result = bool(predicate(payload))
        predicate_state["calls"] += 1
        predicate_state["last_result"] = result
        predicate_state["last_model"] = _bounded_model(payload)
        return result

    return observed


async def _capture_dom_snapshot(
    page: Page, observations: dict, key: str, phase: str,
) -> None:
    """Безопасный снимок Data-grid: только координаты и видимый текст ячеек."""
    state = observations.setdefault(key, {})
    records = await _spreadsheet_records(page)
    state.setdefault("dom_snapshots", {})[phase] = records[:100]


async def _menu_action(page: Page, x: int, y: int, item_text: str) -> None:
    """Штатное контекстное меню jspreadsheet по data-cell."""
    cell = _grid_cell(page, x, y)
    await expect(cell).to_be_visible()
    await cell.click(button="right")
    item = page.get_by_text(item_text, exact=True)
    await expect(item).to_have_count(1)
    await expect(item).to_be_visible()
    await item.click()


async def _fill_grid_cell(page: Page, x: int, y: int, value: object) -> None:
    cell = _grid_cell(page, x, y)
    await expect(cell).to_be_visible()
    await _edit_cell_text(page, cell, str(value))


async def _clear_grid_cell(page: Page, x: int, y: int) -> None:
    cell = _grid_cell(page, x, y)
    await expect(cell).to_be_visible()
    await cell.dblclick()
    await page.keyboard.press("ControlOrMeta+A")
    await page.keyboard.press("Backspace")
    await page.keyboard.press("Enter")


async def read_bounded_matrix(
    page: Page, height: int, width: int, *, timeout: float = 10.0,
    predicate=None,
) -> tuple[list[list[str]], list[dict]]:
    """Чтение ровно height×width data-ячеек с ожиданием конкретного изменения.

    Padded grid 10×10 всегда заполнен DOM, поэтому одного наличия ячеек
    недостаточно: вызывающий передаёт predicate ожидаемого состояния.
    """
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
        present = all(cell != "<ОТСУТСТВУЕТ>" for row in matrix for cell in row)
        if present and (predicate is None or predicate(matrix)):
            return matrix, outside
        if time.monotonic() >= deadline:
            return matrix, outside
        await page.wait_for_timeout(200)


async def row_insert_delete_case(page: Page, url: str, read_snapshot) -> None:
    """Вставка ряда → заполнение → save/reopen → удаление → возврат baseline."""
    console_errors = _watch_console(page)
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    before = chart_data(item)
    baseline = bar_sheet_matrix(item)
    after_index = 0
    insert_row_index = after_index + 2  # строка заголовка + ряды до вставки
    width = len(baseline[0])
    blank_row = [""] * width
    new_label = "РядДобавленный"
    new_values = [1000 + (index + 1) * 7 for index in range(len(before["dataLabels"]))]
    expected_blank = insert_matrix_row(baseline, insert_row_index, blank_row)
    expected_filled = replace_matrix_row(
        expected_blank, insert_row_index, [new_label, *(str(value) for value in new_values)]
    )
    dataset_index = after_index + 1

    await open_chart_data_tab(page, item_id)
    await _menu_action(page, x=1, y=after_index + 1, item_text="Вставить строку после")
    actual, outside = await read_spreadsheet_matrix(page, expected_blank)
    assert actual == expected_blank, "Пустая вставленная строка не отражена в UI"
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    await _fill_grid_cell(page, 0, insert_row_index, new_label)
    for column, value in enumerate(new_values, start=1):
        await _fill_grid_cell(page, column, insert_row_index, value)
    actual, outside = await read_spreadsheet_matrix(page, expected_filled)
    assert actual == expected_filled, "Введённые значения ряда не отражены в UI"
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    def inserted(payload):
        items = chart_items(payload, "bar")
        if len(items) != 1:
            return False
        data = chart_data(items[0])
        return (
            len(data["datasets"]) == len(before["datasets"]) + 1
            and data["datasets"][dataset_index]["label"] == new_label
            and data["datasets"][dataset_index]["values"] == new_values
        )

    snapshot = await save_reopen(page, url, read_snapshot, inserted)
    inserted_content = chart_data(_bar_item(snapshot))
    assert_row_inserted(
        before, inserted_content, index=dataset_index, label=new_label, values=new_values,
    )

    # Проверяем сохранённую заполненную матрицу в UI до удаления вставленного ряда.
    await open_chart_data_tab(page, item_id)
    actual, outside = await read_spreadsheet_matrix(page, expected_filled)
    assert actual == expected_filled, "Сохранённый вставленный ряд не отражён в UI после reopen"
    assert not outside, f"Непустые данные после reopen вставленного ряда: {outside}"

    # contextMenu в JSpreadsheet требует x >= dataOffsetLeft: x=0 — служебный номер строки.
    await _menu_action(page, x=1, y=insert_row_index, item_text="Удалить выбранные строки")
    actual, outside = await read_spreadsheet_matrix(page, baseline)
    assert actual == baseline, "Удаление вставленного ряда не восстановило UI-матрицу"
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    def restored(payload):
        items = chart_items(payload, "bar")
        return len(items) == 1 and semantic_projection(chart_data(items[0])) == semantic_projection(before)

    snapshot2 = await save_reopen(page, url, read_snapshot, restored)
    assert_semantic_equal(before, chart_data(_bar_item(snapshot2)), "Удаление ряда не восстановило данные")
    assert not console_errors, f"Console errors: {console_errors}"


async def column_insert_delete_case(
    page: Page, url: str, read_snapshot, observation: dict | None = None,
) -> None:
    """Вставка категории → заполнение → save/reopen → удаление → baseline."""
    observation = observation if observation is not None else {}
    _watch_document_requests(page, observation, "column_insert")
    console_errors = _watch_console(page)
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    before = chart_data(item)
    baseline = bar_sheet_matrix(item)
    after_index = 0
    insert_column_index = after_index + 2  # col0 — имена рядов
    new_label = "КатегорияДобавленная"
    new_values = [2000 + (index + 1) * 11 for index in range(len(before["datasets"]))]
    blank_column = [""] * len(baseline)
    expected_blank = insert_matrix_column(baseline, insert_column_index, blank_column)
    filled_column = [new_label, *(str(value) for value in new_values)]
    # Заполняем уже вставленный пустой столбец, а не заменяем исходный:
    # replace_matrix_column(baseline, ...) сузил бы матрицу до 8 колонок и стёр
    # прежнюю категорию, тогда как после вставки их девять.
    expected_filled = replace_matrix_column(expected_blank, insert_column_index, filled_column)
    category_index = after_index + 1
    observation["column_insert"]["expected"] = {
        "insert_column_index": insert_column_index,
        "category_index": category_index,
        "label": new_label,
        "values": new_values,
    }

    await open_chart_data_tab(page, item_id)
    # Операции со столбцами доступны в контекстном меню заголовка столбца.
    # Команда «после» вставляет столбец СРАЗУ ПОСЛЕ выбранного: чтобы новая
    # категория оказалась в индексе insert_column_index, выбираем предыдущий
    # заголовок (addressный DOM-контроль: header x=2 → пустой столбец x=3).
    await _column_header_menu_action(page, insert_column_index - 1, "Вставить столбец после")
    actual, outside = await read_spreadsheet_matrix(page, expected_blank)
    await _capture_dom_snapshot(page, observation, "column_insert", "after_insert")
    assert actual == expected_blank, "Пустая вставленная категория не отражена в UI"
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    await _fill_grid_cell(page, insert_column_index, 0, new_label)
    for row_index, value in enumerate(new_values, start=1):
        await _fill_grid_cell(page, insert_column_index, row_index, value)
    actual, outside = await read_spreadsheet_matrix(page, expected_filled)
    await _capture_dom_snapshot(page, observation, "column_insert", "after_fill")
    assert actual == expected_filled, "Введённые значения категории не отражены в UI"
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    def inserted(payload):
        items = chart_items(payload, "bar")
        if len(items) != 1:
            return False
        data = chart_data(items[0])
        return (
            len(data["dataLabels"]) == len(before["dataLabels"]) + 1
            and data["dataLabels"][category_index] == new_label
            and all(
                row["values"][category_index] == new_values[index]
                for index, row in enumerate(data["datasets"])
            )
        )

    snapshot = await save_reopen(
        page, url, read_snapshot,
        _observed_predicate(inserted, observation, "column_insert"),
        observe_target_save=True,
    )
    assert_column_inserted(
        before, chart_data(_bar_item(snapshot)),
        index=category_index, label=new_label, values=new_values,
    )

    # Проверяем сохранённую заполненную матрицу в UI до удаления вставленной категории.
    await open_chart_data_tab(page, item_id)
    actual, outside = await read_spreadsheet_matrix(page, expected_filled)
    await _capture_dom_snapshot(page, observation, "column_insert", "after_reopen")
    assert actual == expected_filled, "Сохранённая вставленная категория не отражена в UI после reopen"
    assert not outside, f"Непустые данные после reopen вставленной категории: {outside}"

    # Удаление вставленной категории — также через меню заголовка её столбца.
    await _column_header_menu_action(page, insert_column_index, "Удалить выбранные столбцы")
    actual, outside = await read_spreadsheet_matrix(page, baseline)
    await _capture_dom_snapshot(page, observation, "column_insert", "after_delete")
    assert actual == baseline, "Удаление вставленной категории не восстановило UI-матрицу"
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    def restored(payload):
        items = chart_items(payload, "bar")
        return len(items) == 1 and semantic_projection(chart_data(items[0])) == semantic_projection(before)

    snapshot2 = await save_reopen(page, url, read_snapshot, restored, observe_target_save=True)
    assert_semantic_equal(before, chart_data(_bar_item(snapshot2)), "Удаление категории не восстановило данные")
    assert not console_errors, f"Console errors: {console_errors}"


async def total_row_toggle_case(page: Page, url: str, read_snapshot, observation: dict | None = None) -> None:
    """Показать/скрыть строку 100% с сохранением и независимым read-back."""
    observation = observation if observation is not None else {}
    _watch_document_requests(page, observation, "total_row")
    observation["total_row"]["expected"] = {"shown": True, "hidden": False}
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    before_item = item
    before = chart_data(item)
    baseline = bar_sheet_matrix(item)
    assert chart_data_layout(item) == 0, "Сценарий строки 100% ожидает исходный layout0"
    assert total_row_flag(item) is False, "Строка 100% уже включена в baseline"

    await open_chart_data_tab(page, item_id)
    await page.get_by_text("Показать строку 100%", exact=True).click()
    shown_matrix, outside = await read_bounded_matrix(
        page, len(baseline) + 1, len(baseline[0]),
        # Ожидаемое изменение — появление строки "100%", а не просто filled padding.
        predicate=lambda matrix: any("100%" in cell for row in matrix for cell in row),
    )
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"
    _, _ = single_inserted_row(baseline, shown_matrix)

    def shown(payload):
        items = chart_items(payload, "bar")
        return len(items) == 1 and total_row_flag(items[0]) is True

    shown_snapshot = await save_reopen(
        page, url, read_snapshot, _observed_predicate(shown, observation, "total_row_shown")
    )
    shown_item = _bar_item(shown_snapshot)
    assert_total_row_shown(
        before_item, shown_item,
        baseline_matrix=baseline, shown_matrix=shown_matrix,
    )

    await open_chart_data_tab(page, item_id)
    reopened_shown, outside = await read_bounded_matrix(
        page, len(baseline) + 1, len(baseline[0]),
        predicate=lambda matrix: any("100%" in cell for row in matrix for cell in row),
    )
    assert not outside, f"Непустые данные после reopen: {outside}"
    assert_total_row_shown(
        before_item, shown_item,
        baseline_matrix=baseline, shown_matrix=reopened_shown,
    )

    await page.get_by_text("Скрыть строку 100%", exact=True).click()
    hidden_matrix, outside = await read_bounded_matrix(
        page, len(baseline), len(baseline[0]),
        # Ожидаемое изменение — возврат к исходной UI-матрице без строки 100%.
        predicate=lambda matrix: matrix == baseline,
    )
    assert hidden_matrix == baseline, "Скрытие строки 100% не вернуло UI-матрицу"
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    def hidden(payload):
        items = chart_items(payload, "bar")
        return len(items) == 1 and total_row_flag(items[0]) is False

    hidden_snapshot = await save_reopen(
        page, url, read_snapshot, _observed_predicate(hidden, observation, "total_row_hidden")
    )
    hidden_item = _bar_item(hidden_snapshot)
    assert_total_row_hidden(
        before_item, hidden_item,
        baseline_matrix=baseline, hidden_matrix=hidden_matrix,
    )

    # После повторного save/reopen явно сравниваем финальную UI-матрицу, а не только модель.
    await open_chart_data_tab(page, item_id)
    reopened_hidden, outside = await read_bounded_matrix(
        page, len(baseline), len(baseline[0]),
        predicate=lambda matrix: matrix == baseline,
    )
    assert not outside, f"Непустые данные после скрытия/reopen: {outside}"
    assert reopened_hidden == baseline, "Скрытие строки 100% не сохранилось в UI после reopen"


async def long_label_case(page: Page, url: str, read_snapshot, observation: dict | None = None) -> None:
    """Длинная категория >=300 символов сохраняется точно, остальные данные прежние."""
    observation = observation if observation is not None else {}
    _watch_document_requests(page, observation, "long_label")
    console_errors = _watch_console(page)
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    before = chart_data(item)
    index = 0
    old_label = before["dataLabels"][index]
    new_label = "ДлиннаяКатегория" * 20
    assert len(new_label) >= 300
    observation["long_label"]["expected"] = {
        "index": index, "length": len(new_label), "prefix": new_label[:40],
    }

    await open_chart_data_tab(page, item_id)
    cell = await _named_spreadsheet_cell(page, old_label)
    await _edit_cell_text(page, cell, new_label)
    await _capture_dom_snapshot(page, observation, "long_label", "after_edit")

    def saved(payload):
        items = chart_items(payload, "bar")
        return len(items) == 1 and chart_data(items[0])["dataLabels"][index] == new_label

    snapshot = await save_reopen(
        page, url, read_snapshot, _observed_predicate(saved, observation, "long_label"),
        observe_target_save=True,
    )
    after = chart_data(_bar_item(snapshot))
    assert_long_label(before, after, target="category", index=index, value=new_label)

    await open_chart_data_tab(page, item_id)
    await _capture_dom_snapshot(page, observation, "long_label", "after_reopen")
    await expect(page.get_by_role("cell").filter(has_text=new_label)).to_have_count(1)
    assert not console_errors, f"Console errors: {console_errors}"


async def clear_numeric_cell_case(
    page: Page, url: str, read_snapshot, observation: dict | None = None,
) -> None:
    """Ручная очистка внутренней ячейки: typed characterization, не product FAIL."""
    observation = observation if observation is not None else {}
    _watch_document_requests(page, observation, "clear_cell")
    cell_state = observation.setdefault("clear_cell", {})
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    before = chart_data(item)
    dataset_index = 0
    category_index = 0
    original_value = before["datasets"][dataset_index]["values"][category_index]
    cell_state.update({
        "dataset_index": dataset_index,
        "category_index": category_index,
        "original_value": original_value,
        "status": "PENDING",
    })

    await open_chart_data_tab(page, item_id)
    target = _grid_cell(page, category_index + 1, dataset_index + 1)
    await expect(target).to_be_visible()
    assert str(original_value) in await target.inner_text(), "Ячейка не содержит ожидаемого числа"
    await _clear_grid_cell(page, category_index + 1, dataset_index + 1)
    ui_after_clear = await _grid_cell(page, category_index + 1, dataset_index + 1).inner_text()
    cell_state["ui_after_clear"] = ui_after_clear

    # Ожидаем реальное изменение именно целевой ячейки: len(bar)==1 истинно
    # ещё до сохранения очистки и не является receipt документа.
    def target_changed(payload):
        items = chart_items(payload, "bar")
        if len(items) != 1:
            return False
        try:
            value = chart_data(items[0])["datasets"][dataset_index]["values"][category_index]
        except (KeyError, IndexError, TypeError):
            return False
        return value != original_value

    snapshot = await save_reopen(
        page, url, read_snapshot, _observed_predicate(target_changed, observation, "clear_cell")
    )
    after = chart_data(_bar_item(snapshot))
    raw_after = after["datasets"][dataset_index]["values"][category_index]
    cell_state["serialized_after_save"] = raw_after
    await open_chart_data_tab(page, item_id)
    ui_after_reopen = await _grid_cell(page, category_index + 1, dataset_index + 1).inner_text()
    cell_state["ui_after_reopen"] = ui_after_reopen
    assert raw_after != original_value, (
        f"Очистка ячейки не сохранена: original={original_value!r}, serialized={raw_after!r}"
    )
    try:
        result = classify_cleared_cell(
            before, after,
            dataset_index=dataset_index, category_index=category_index,
            ui_text=ui_after_reopen,
        )
    except CellClearOracleGap as error:
        cell_state.update({
            "status": "ORACLE_GAP",
            "detail": str(error),
            "serialized": raw_after,
        })
        raise
    cell_state.update({
        "status": result["status"],
        "serialized": result["serialized"],
        "ui_text": result["ui_text"],
    })
    assert result["status"] in ("EMPTY", "ZERO", "ZERO_STRING"), (
        f"Неподдерживаемая сериализация очистки: {result}, UI до reopen={ui_after_clear!r}"
    )


async def transpose_chart_case(
    page: Page, url: str, read_snapshot, observation: dict | None = None,
) -> None:
    """'Транспонировать диаграмму': DOM прежний, роли данных меняются и возвращаются."""
    observation = observation if observation is not None else {}
    _watch_document_requests(page, observation, "chart_transpose")
    await open_editor(page, url)
    item = await create_bar(page, read_snapshot)
    item_id = item["id"]
    before_item = item
    before = chart_data(item)
    assert chart_data_layout(item) == 0, "Сценарий ожидает исходный layout0"
    baseline = bar_sheet_matrix(item)

    await open_chart_data_tab(page, item_id)
    actual, outside = await read_spreadsheet_matrix(page, baseline)
    assert actual == baseline, "Исходная UI-матрица не совпала с моделью"
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    button = page.get_by_text("Транспонировать диаграмму", exact=True)
    await expect(button).to_be_visible()
    await button.click()
    actual, outside = await read_spreadsheet_matrix(page, baseline)
    assert actual == baseline, "transpose_chart изменил видимую матрицу при layout0"
    assert not outside, f"Непустые данные вне ожидаемой области: {outside}"

    def once(payload):
        items = chart_items(payload, "bar")
        return (
            len(items) == 1
            and chart_data_layout(items[0]) != chart_data_layout(before_item)
            and [row["label"] for row in chart_data(items[0])["datasets"]]
            == before["dataLabels"]
        )

    snapshot = await save_reopen(
        page, url, read_snapshot, _observed_predicate(once, observation, "chart_transpose_once")
    )
    transposed_item = _bar_item(snapshot)
    assert_chart_transpose_semantics(before_item, transposed_item)
    assert layout_aware_sheet_matrix(transposed_item) == baseline, (
        "layout-aware ожидаемая матрица после transpose_chart не равна исходной UI-матрице"
    )

    await open_chart_data_tab(page, item_id)
    actual, outside = await read_spreadsheet_matrix(page, layout_aware_sheet_matrix(transposed_item))
    assert actual == baseline, "UI после reopen не сохранил исходную видимую матрицу"
    assert not outside, f"Непустые данные после reopen: {outside}"

    await page.get_by_text("Транспонировать диаграмму", exact=True).click()
    actual, outside = await read_spreadsheet_matrix(page, baseline)
    assert actual == baseline, "Обратный transpose_chart изменил видимую матрицу"
    assert not outside, f"Непустые данные после обратного действия: {outside}"

    def twice(payload):
        items = chart_items(payload, "bar")
        return (
            len(items) == 1
            and chart_data_layout(items[0]) == chart_data_layout(before_item)
            and semantic_projection(chart_data(items[0])) == semantic_projection(before)
        )

    snapshot2 = await save_reopen(
        page, url, read_snapshot, _observed_predicate(twice, observation, "chart_transpose_twice")
    )
    restored = chart_data(_bar_item(snapshot2))
    assert_semantic_equal(before, restored, "Обратный transpose_chart не восстановил данные")
    assert chart_data_layout(_bar_item(snapshot2)) == chart_data_layout(before_item)
