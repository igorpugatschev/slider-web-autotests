"""Regular regression coverage for native table resize actions in the editor."""

from __future__ import annotations

import json

import allure
import pytest
from playwright.sync_api import Page

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.editor_tables_helpers import (
    assert_table_cell_texts,
    assert_table_shape,
    assert_table_visible_cells,
    create_table,
    fill_table_cells,
    resize_table_right_handle,
    single_click_cell,
)


@pytest.fixture(scope="function")
def editor_tables_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_tables_editor(page: Page, ui_base_url, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


def _table_item(payload: dict) -> dict:
    return next(
        item
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
        if item.get("type") == "chart" and item.get("chartType") == "table"
    )


def _table_data(payload: dict) -> dict:
    value = _table_item(payload)["chartData"]
    return json.loads(value) if isinstance(value, str) else value


def _drag_handle(
    page: Page,
    selector: str,
    delta_x: float,
    delta_y: float,
    *,
    shift: bool = False,
) -> None:
    handle = page.locator(f"{selector}:visible")
    assert handle.count() == 1, f"Ожидался один видимый resize handle: {selector}"
    box = handle.bounding_box()
    assert box, f"Resize handle не имеет bounding box: {selector}"
    start_x = box["x"] + box["width"] / 2
    start_y = box["y"] + box["height"] / 2
    page.mouse.move(start_x, start_y)
    if shift:
        page.keyboard.down("Shift")
    try:
        page.mouse.down()
        page.mouse.move(start_x + delta_x, start_y + delta_y, steps=10)
        page.mouse.up()
    finally:
        if shift:
            page.keyboard.up("Shift")


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-RESIZE-001: right resize handle changes table width")
def test_editor_table_right_resize_handle_changes_width_and_keeps_shape(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    resize_result = resize_table_right_handle(authed_page, delta_x=80)
    before_width = resize_result["before"]["rect"]["width"]
    after_width = resize_result["after"]["rect"]["width"]

    assert after_width - before_width > 40, (
        f"Right resize handle не изменил ширину достаточно заметно: {resize_result}"
    )
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=9)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.story("EDIT-TABLE-RESIZE-002: right resize preserves existing cell text")
def test_editor_table_right_resize_handle_preserves_cell_text(
    authed_page: Page, ui_base_url, editor_tables_presentation
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)

    create_table(authed_page, rows=3, columns=3)
    values = [(1, 1, "Resize A1"), (2, 2, "Resize B2"), (3, 3, "Resize C3")]
    fill_table_cells(authed_page, values)

    resize_table_right_handle(authed_page, delta_x=80)
    assert_table_shape(authed_page, rows=3, columns=3)
    assert_table_visible_cells(authed_page, visible_cells=9)
    assert_table_cell_texts(authed_page, values)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.story("bottom-right corner resize persists geometry without data loss")
def test_editor_table_corner_resize_persists_geometry_and_cell_text(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_presentation,
):
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    values = [(1, 1, "Corner A1"), (2, 2, "Corner B2")]
    fill_table_cells(authed_page, values)

    before_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: any(
            item.get("chartType") == "table"
            for slide in payload.get("slides", [])
            for item in slide.get("items", [])
        ),
        description="таблица сохранена до corner resize",
    )
    before_item = _table_item(before_payload)
    before_width = float(before_item["width"])
    before_height = float(before_item["height"])

    single_click_cell(authed_page, row=1, column=1)
    handle = authed_page.locator('#resizer[class*="resize_bottom_right"]:visible')
    assert handle.count() == 1, "Не найден единственный видимый bottom-right resize handle"
    box = handle.bounding_box()
    assert box, "Bottom-right resize handle не имеет bounding box"
    start_x = box["x"] + box["width"] / 2
    start_y = box["y"] + box["height"] / 2
    authed_page.mouse.move(start_x, start_y)
    authed_page.mouse.down()
    authed_page.mouse.move(start_x + 80, start_y + 60, steps=10)
    authed_page.mouse.up()

    resized = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: float(_table_item(payload).get("width", 0)) > before_width
        and float(_table_item(payload).get("height", 0)) > before_height,
        description="corner resize увеличил и сохранил ширину и высоту table item",
    )
    resized_item = _table_item(resized)
    assert float(resized_item["width"]) > before_width
    assert float(resized_item["height"]) > before_height

    authed_page.reload(wait_until="domcontentloaded")
    assert_table_shape(authed_page, rows=2, columns=2)
    assert_table_cell_texts(authed_page, values)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.story("cell border resize persists one column and one row size")
def test_editor_table_cell_border_resize_persists_row_and_column_sizes(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_presentation,
):
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    values = [(1, 1, "Resize A1"), (2, 2, "Resize B2")]
    fill_table_cells(authed_page, values)
    before = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: any(
            item.get("chartType") == "table"
            for slide in payload.get("slides", [])
            for item in slide.get("items", [])
        ),
        description="таблица сохранена до resize границ ячейки",
    )
    before_data = _table_data(before)["data"]
    before_columns = list(before_data["columns"]["sizes"])
    before_rows = list(before_data["rows"]["sizes"])

    single_click_cell(authed_page, row=1, column=1)
    _drag_handle(authed_page, '[data-handle-side="right"]', 45, 0)
    single_click_cell(authed_page, row=1, column=1)
    _drag_handle(authed_page, '[data-handle-side="bottom"]', 0, 35)

    resized = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: (
            _table_data(payload)["data"]["columns"]["sizes"][0] > before_columns[0]
            and _table_data(payload)["data"]["rows"]["sizes"][0] > before_rows[0]
        ),
        description="изменённые размеры первой колонки и строки сохранены",
    )
    resized_data = _table_data(resized)["data"]
    resized_columns = resized_data["columns"]["sizes"]
    resized_rows = resized_data["rows"]["sizes"]
    assert resized_columns[1] < before_columns[1]
    assert resized_rows[1] == before_rows[1]
    assert abs(sum(resized_columns) - sum(before_columns)) < 2
    assert sum(resized_rows) > sum(before_rows)

    authed_page.reload(wait_until="domcontentloaded")
    assert_table_shape(authed_page, rows=2, columns=2)
    assert_table_cell_texts(authed_page, values)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor table resize")
@allure.label("source_task", "27102")
@allure.story("уменьшение таблицы сохраняет минимальную общую высоту и данные")
@pytest.mark.parametrize("rows", [1, 3])
def test_editor_table_shrink_respects_minimum_total_row_height(
    authed_page: Page, ui_base_url, editor_tables_presentation, api_client, auth_token, rows,
):
    failures, console = _open_tables_editor(authed_page, ui_base_url, editor_tables_presentation)
    create_table(authed_page, rows=rows, columns=2)
    values = [(1, 1, "Minimum height"), (rows, 2, "Last row")]
    fill_table_cells(authed_page, values)
    single_click_cell(authed_page, row=1, column=1)
    handle = '#resizer[class*="resize_bottom_right"]'
    _drag_handle(authed_page, handle, delta_x=0, delta_y=180)
    grown = wait_for_presentation_json(
        authed_page, api_client, auth_token, editor_tables_presentation,
        lambda data: any(
            item.get("chartType") == "table" and float(item.get("height", 0)) > rows * 50 + 100
            for slide in data.get("slides", []) for item in slide.get("items", [])
        ),
        description="таблица увеличена перед проверкой нижней границы",
    )
    grown_height = float(_table_item(grown)["height"])
    _drag_handle(authed_page, handle, delta_x=0, delta_y=-500)
    authed_page.keyboard.press("ControlOrMeta+S")
    shrunk = wait_for_presentation_json(
        authed_page, api_client, auth_token, editor_tables_presentation,
        lambda data: float(_table_item(data)["height"]) < grown_height - 20,
        description="уменьшение таблицы сохранено",
    )
    assert float(_table_item(shrunk)["height"]) >= rows * 50
    assert len(_table_data(shrunk)["data"]["rows"]["sizes"]) == rows
    authed_page.reload(wait_until="domcontentloaded")
    assert_table_shape(authed_page, rows=rows, columns=2)
    assert_table_cell_texts(authed_page, values)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor table resize")
@allure.label("source_task", "28556")
@allure.story("повторный shrink/grow не накапливает дрейф геометрии и данных")
def test_editor_table_repeated_horizontal_shrink_grow_is_reversible(
    authed_page: Page,
    ui_base_url,
    editor_tables_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    values = [(1, 1, "Short"), (1, 2, "A long wrapping value for resize"), (2, 2, "Tail")]
    fill_table_cells(authed_page, values)

    initial = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: all(value[2] in json.dumps(payload, ensure_ascii=False) for value in values),
        description="исходные данные таблицы сохранены",
    )
    initial_item = _table_item(initial)
    initial_width = float(initial_item["width"])
    initial_height = float(initial_item["height"])

    for _ in range(3):
        resize_table_right_handle(authed_page, delta_x=-70)
        resize_table_right_handle(authed_page, delta_x=70)

    authed_page.keyboard.press("ControlOrMeta+S")
    final = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: abs(float(_table_item(payload)["width"]) - initial_width) <= 3,
        description="ширина таблицы вернулась к исходной без накопительного дрейфа",
    )
    final_item = _table_item(final)
    assert abs(float(final_item["width"]) - initial_width) <= 3
    assert abs(float(final_item["height"]) - initial_height) <= 3
    assert_table_cell_texts(authed_page, values)

    authed_page.reload(wait_until="domcontentloaded")
    assert_table_shape(authed_page, rows=2, columns=2)
    assert_table_cell_texts(authed_page, values)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor table resize")
@allure.label("source_task", "28556")
@allure.story("горизонтальный resize сохраняет дробную позицию таблицы")
def test_editor_table_horizontal_resize_preserves_fractional_position(
    authed_page: Page,
    ui_base_url,
    editor_tables_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda current: any(
            item.get("chartType") == "table"
            for slide in current.get("slides", [])
            for item in slide.get("items", [])
        ),
        description="таблица сохранена до подготовки дробной геометрии",
    )
    table = _table_item(payload)
    table["left"] = 100.75
    table["top"] = 99.5
    set_presentation_json(
        api_client, auth_token, editor_tables_presentation, payload
    )

    authed_page.reload(wait_until="domcontentloaded")
    assert_table_shape(authed_page, rows=2, columns=2)
    resize_table_right_handle(authed_page, delta_x=70)
    resize_table_right_handle(authed_page, delta_x=-70)
    authed_page.keyboard.press("ControlOrMeta+S")

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda current: abs(float(_table_item(current)["width"]) - float(table["width"])) <= 3,
        description="ширина таблицы вернулась к исходной после обратного resize",
    )
    saved_table = _table_item(saved)
    assert float(saved_table["left"]) == pytest.approx(100.75, abs=0.05)
    assert float(saved_table["top"]) == pytest.approx(99.5, abs=0.05)
    authed_page.reload(wait_until="domcontentloaded")
    assert_table_shape(authed_page, rows=2, columns=2)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor table resize")
@allure.label("source_task", "28556")
@allure.story("resize участвует в undo/redo и сохраняется после reload")
def test_editor_table_resize_round_trips_through_undo_redo_and_reload(
    authed_page: Page,
    ui_base_url,
    editor_tables_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    values = [(1, 1, "Short"), (1, 2, "Wrapping content for history")]
    fill_table_cells(authed_page, values)
    initial = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: all(value[2] in json.dumps(payload, ensure_ascii=False) for value in values),
        description="таблица сохранена до resize history",
    )
    initial_width = float(_table_item(initial)["width"])

    resize_table_right_handle(authed_page, delta_x=-70)
    resized = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: float(_table_item(payload)["width"]) < initial_width - 30,
        description="уменьшение таблицы сохранено перед undo",
    )
    resized_width = float(_table_item(resized)["width"])

    undo = authed_page.get_by_role("button", name="Undo action", exact=True)
    redo = authed_page.get_by_role("button", name="Redo action", exact=True)
    undo.click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: abs(float(_table_item(payload)["width"]) - initial_width) <= 3,
        description="undo восстановил исходную ширину таблицы",
    )
    redo.click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: abs(float(_table_item(payload)["width"]) - resized_width) <= 3,
        description="redo восстановил уменьшенную ширину таблицы",
    )
    authed_page.reload(wait_until="domcontentloaded")
    assert_table_shape(authed_page, rows=2, columns=2)
    assert_table_cell_texts(authed_page, values)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor table resize")
@allure.label("source_task", "28556")
@allure.story("минимальная ширина не обрезает широкий одиночный glyph")
@pytest.mark.parametrize("glyph", ["W", "漢", "🧩"])
def test_editor_table_minimum_width_keeps_single_glyph_visible(
    authed_page: Page,
    ui_base_url,
    editor_tables_presentation,
    glyph: str,
):
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_presentation
    )
    create_table(authed_page, rows=1, columns=1)
    fill_table_cells(authed_page, [(1, 1, glyph)])
    resize_table_right_handle(authed_page, delta_x=-1_000)
    metrics = authed_page.evaluate(
        """
        () => {
            const cell = document.querySelector('#editorLayer [data-cell="0-0"]');
            const content = cell?.querySelector('.cell-content, [class*="cell-content"], [contenteditable="true"]');
            if (!(cell instanceof HTMLElement) || !(content instanceof HTMLElement)) return null;
            const cellRect = cell.getBoundingClientRect();
            const contentRect = content.getBoundingClientRect();
            return {
                cellWidth: cellRect.width,
                contentWidth: contentRect.width,
                scrollWidth: content.scrollWidth,
                clientWidth: content.clientWidth,
                overflowLeft: contentRect.left < cellRect.left - 1,
                overflowRight: contentRect.right > cellRect.right + 1,
            };
        }
        """
    )
    assert metrics, "Не удалось измерить glyph после уменьшения таблицы"
    assert metrics["cellWidth"] > 0
    assert not metrics["overflowLeft"] and not metrics["overflowRight"], metrics
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor table resize")
@allure.label("source_task", "28556")
@allure.story("Shift corner resize сохраняет валидную геометрию и данные")
def test_editor_table_shift_corner_resize_persists_valid_geometry(
    authed_page: Page,
    ui_base_url,
    editor_tables_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    values = [(1, 1, "Shift A1"), (2, 2, "Shift B2")]
    fill_table_cells(authed_page, values)
    before = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: all(value[2] in json.dumps(payload, ensure_ascii=False) for value in values),
        description="таблица сохранена до Shift resize",
    )
    before_item = _table_item(before)
    single_click_cell(authed_page, row=1, column=1)
    _drag_handle(
        authed_page,
        '#resizer[class*="resize_bottom_right"]',
        -80,
        -50,
        shift=True,
    )
    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_presentation,
        lambda payload: abs(float(_table_item(payload)["width"]) - float(before_item["width"])) > 10,
        description="Shift corner resize сохранён",
    )
    saved_item = _table_item(saved)
    assert float(saved_item["width"]) > 0
    assert float(saved_item["height"]) > 0
    authed_page.reload(wait_until="domcontentloaded")
    assert_table_shape(authed_page, rows=2, columns=2)
    assert_table_cell_texts(authed_page, values)
    assert_editor_health(authed_page, failures, console)
