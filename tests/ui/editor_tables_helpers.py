"""Reusable helpers for regular Editor table regression tests."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect

from tests.ui.editor_content_helpers import click_content_tool


TABLE_PICKER_CELL_SELECTOR = '[class*="cell_peaker"]:not([class*="box_cell_peaker"])'
TABLE_CONTAINER_SELECTOR = '#editorLayer [class*="table_container"]'
TABLE_CONTEXT_MENU_SELECTOR = ".contextMenu"
TABLE_RESIZE_RIGHT_HANDLE_SELECTOR = '#resizer[class*="resize_right"]'

TABLE_ADD_ROW_BELOW_LABEL = "Добавить строку снизу"
TABLE_ADD_COLUMN_RIGHT_LABEL = "Добавить столбец справа"
TABLE_DELETE_ROW_LABEL = "Удалить строку"
TABLE_DELETE_COLUMN_LABEL = "Удалить столбец"


def open_table_picker(page: Page) -> None:
    click_content_tool(page, "table")
    picker_cells = page.locator(TABLE_PICKER_CELL_SELECTOR)
    expect(picker_cells.first).to_be_visible(timeout=10_000)
    assert picker_cells.count() == 100, "Ожидали ровно 100 логических ячеек table picker"


def select_table_size(page: Page, rows: int, columns: int) -> None:
    assert 1 <= rows <= 10, f"rows вне диапазона 1..10: {rows}"
    assert 1 <= columns <= 10, f"columns вне диапазона 1..10: {columns}"
    picker_cells = page.locator(TABLE_PICKER_CELL_SELECTOR)
    expect(picker_cells.first).to_be_visible(timeout=10_000)
    expected_index = (rows - 1) * 10 + (columns - 1)
    cell = picker_cells.nth(expected_index)
    cell.hover()
    expect(page.get_by_text(f"Вставить таблицу {rows}x{columns}", exact=True)).to_be_visible(timeout=5_000)
    cell.click()


def create_table(page: Page, rows: int, columns: int) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(2):
        tables_before = len(read_editor_tables_state(page)["tables"])
        open_table_picker(page)
        select_table_size(page, rows, columns)
        try:
            return wait_for_editor_table(page, rows=rows, columns=columns)
        except (AssertionError, PlaywrightTimeoutError) as exc:
            last_error = exc
            tables_after = len(read_editor_tables_state(page)["tables"])
            if attempt == 0 and tables_after == tables_before:
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)
                continue
            raise
    raise AssertionError(f"Таблица {rows}x{columns} не создана") from last_error


def read_editor_tables_state(page: Page) -> dict[str, Any]:
    return page.evaluate(
        """
        () => {
            const rectData = (node) => {
                const rect = node.getBoundingClientRect();
                return {
                    x: rect.x,
                    y: rect.y,
                    width: rect.width,
                    height: rect.height,
                    centerX: rect.x + rect.width / 2,
                    centerY: rect.y + rect.height / 2,
                };
            };
            const textOf = (cell) => {
                const content = cell.querySelector('.cell-content, [class*="cell-content"], textarea, input, [contenteditable="true"]');
                if (!content) return (cell.innerText || '').trim();
                if ('value' in content && content.value !== undefined) return String(content.value).trim();
                return (content.innerText || content.textContent || '').trim();
            };
            const tables = Array.from(document.querySelectorAll('#editorLayer [class*="table_container"]'));
            return {
                tables: tables.map((table, tableIndex) => {
                    const rowNodes = Array.from(table.querySelectorAll('[class*="table_row"]'));
                    const rows = rowNodes.map((row, rowIndex) => {
                        const cellNodes = Array.from(row.children).filter((node) => {
                            if (!(node instanceof HTMLElement)) return false;
                            if (!node.className || !String(node.className).includes('cell')) return false;
                            const rect = node.getBoundingClientRect();
                            return rect.width > 0 && rect.height > 0;
                        });
                        return {
                            rowIndex,
                            cells: cellNodes.map((cell, columnIndex) => ({
                                tableIndex,
                                rowIndex,
                                columnIndex,
                                dataCell: cell.getAttribute('data-cell') || '',
                                text: textOf(cell),
                                rect: rectData(cell),
                            })),
                        };
                    });
                    return {
                        tableIndex,
                        rows: rows.length,
                        columns: Math.max(0, ...rows.map((row) => row.cells.length)),
                        visibleCells: rows.reduce((count, row) => count + row.cells.length, 0),
                        rect: rectData(table),
                        rowData: rows,
                    };
                }),
            };
        }
        """
    )


def wait_for_editor_table(page: Page, rows: int, columns: int, timeout: int = 10_000) -> dict[str, Any]:
    wait_script = """
    ({ rows, columns }) => {
        const tables = Array.from(document.querySelectorAll('#editorLayer [class*="table_container"]'));
        return tables.some((table) => {
            const rowNodes = Array.from(table.querySelectorAll('[class*="table_row"]'));
            const maxColumns = Math.max(
                0,
                ...rowNodes.map((row) => Array.from(row.children).filter((node) => {
                    if (!(node instanceof HTMLElement)) return false;
                    if (!node.className || !String(node.className).includes('cell')) return false;
                    const rect = node.getBoundingClientRect();
                    return rect.width > 0 && rect.height > 0;
                }).length),
            );
            return rowNodes.length === rows && maxColumns === columns;
        });
    }
    """
    page.wait_for_function(wait_script, arg={"rows": rows, "columns": columns}, timeout=timeout)
    page.wait_for_timeout(250)
    page.wait_for_function(wait_script, arg={"rows": rows, "columns": columns}, timeout=timeout)
    state = read_editor_tables_state(page)
    assert state["tables"], "Таблица не появилась в DOM редактора"
    return state


def get_table_cell_rect(
    page: Page,
    row: int,
    column: int,
    table_index: int = 0,
) -> dict[str, float]:
    try:
        page.wait_for_function(
            """
            ({ tableIndex, row, column }) => {
                const table = document.querySelectorAll('#editorLayer [class*="table_container"]')[tableIndex];
                if (!table) return false;
                const rowNode = Array.from(table.querySelectorAll('[class*="table_row"]'))[row - 1];
                if (!rowNode) return false;
                const cells = Array.from(rowNode.children).filter((node) => {
                    if (!(node instanceof HTMLElement)) return false;
                    if (!node.className || !String(node.className).includes('cell')) return false;
                    const rect = node.getBoundingClientRect();
                    return rect.width > 0 && rect.height > 0;
                });
                return Boolean(cells[column - 1]);
            }
            """,
            arg={"tableIndex": table_index, "row": row, "column": column},
            timeout=10_000,
        )
    except PlaywrightTimeoutError as exc:
        debug = read_editor_tables_state(page)
        raise AssertionError(
            f"Ячейка table={table_index} row={row} column={column} не стабилизировалась: {debug}"
        ) from exc
    state = read_editor_tables_state(page)
    try:
        return state["tables"][table_index]["rowData"][row - 1]["cells"][column - 1]["rect"]
    except IndexError as exc:
        raise AssertionError(
            f"Ячейка table={table_index} row={row} column={column} не найдена: {state}"
        ) from exc


def table_cell_locator(page: Page, row: int, column: int, table_index: int = 0):
    table = page.locator(TABLE_CONTAINER_SELECTOR).nth(table_index)
    cell = table.locator(f'[data-cell="{row - 1}-{column - 1}"]').first
    expect(cell).to_be_visible(timeout=10_000)
    return cell


def single_click_cell(page: Page, row: int, column: int, table_index: int = 0) -> None:
    rect = get_table_cell_rect(page, row=row, column=column, table_index=table_index)
    page.mouse.move(rect["centerX"], rect["centerY"])
    page.mouse.click(rect["centerX"], rect["centerY"])


def enter_table_cell_selection_mode(
    page: Page,
    row: int = 1,
    column: int = 1,
    table_index: int = 0,
) -> None:
    state_before = read_editor_tables_state(page)
    table_before = state_before["tables"][table_index]
    wait_for_editor_table(page, rows=table_before["rows"], columns=table_before["columns"])
    single_click_cell(page, row=row, column=column, table_index=table_index)
    double_click_cell(page, row=row, column=column, table_index=table_index)
    wait_for_cell_editing_surface(page)
    page.keyboard.press("Escape")
    wait_for_editor_table(page, rows=table_before["rows"], columns=table_before["columns"])
    page.wait_for_timeout(300)


def select_table_cell_range(
    page: Page,
    start_row: int,
    start_column: int,
    end_row: int,
    end_column: int,
    table_index: int = 0,
) -> None:
    start = get_table_cell_rect(page, row=start_row, column=start_column, table_index=table_index)
    end = get_table_cell_rect(page, row=end_row, column=end_column, table_index=table_index)
    page.mouse.move(start["centerX"], start["centerY"])
    page.mouse.down()
    page.mouse.move(end["centerX"], end["centerY"], steps=12)
    page.mouse.up()
    page.wait_for_timeout(300)


def open_table_cell_context_menu(
    page: Page,
    row: int,
    column: int,
    table_index: int = 0,
    preserve_selection: bool = False,
):
    rect = get_table_cell_rect(page, row=row, column=column, table_index=table_index)
    page.mouse.move(rect["centerX"], rect["centerY"])
    if not preserve_selection:
        page.mouse.click(rect["centerX"], rect["centerY"])
        page.wait_for_timeout(150)
    page.mouse.click(rect["centerX"], rect["centerY"], button="right")
    menu = page.locator(TABLE_CONTEXT_MENU_SELECTOR).first
    expect(menu).to_be_visible(timeout=5_000)
    return menu


def click_table_cell_menu_action(page: Page, *labels: str) -> None:
    assert labels, "Нужно передать хотя бы один пункт меню"
    for label in labels:
        menu = page.locator(TABLE_CONTEXT_MENU_SELECTOR).first
        expect(menu).to_be_visible(timeout=5_000)
        item = menu.get_by_text(label, exact=True).first
        expect(item).to_be_visible(timeout=5_000)
        item.click()
        page.wait_for_timeout(300)


def add_table_row_below(page: Page) -> None:
    click_table_cell_menu_action(page, "Добавить", TABLE_ADD_ROW_BELOW_LABEL)


def add_table_column_right(page: Page) -> None:
    click_table_cell_menu_action(page, "Добавить", TABLE_ADD_COLUMN_RIGHT_LABEL)


def delete_table_row(page: Page) -> None:
    click_table_cell_menu_action(page, "Удалить", TABLE_DELETE_ROW_LABEL)


def delete_table_column(page: Page) -> None:
    click_table_cell_menu_action(page, "Удалить", TABLE_DELETE_COLUMN_LABEL)


def merge_selected_table_cells(page: Page) -> None:
    click_table_cell_menu_action(page, "Объединить ячейки")


def split_selected_table_cell(page: Page) -> None:
    click_table_cell_menu_action(page, "Разъединить ячейки")


def resize_table_right_handle(
    page: Page,
    delta_x: float = 80,
    table_index: int = 0,
) -> dict[str, Any]:
    single_click_cell(page, row=1, column=1, table_index=table_index)
    before = read_editor_tables_state(page)["tables"][table_index]
    handle = page.locator(TABLE_RESIZE_RIGHT_HANDLE_SELECTOR).first
    expect(handle).to_be_visible(timeout=5_000)
    box = handle.bounding_box()
    assert box, "Right resize handle не имеет bounding box"
    start_x = box["x"] + box["width"] / 2
    start_y = box["y"] + box["height"] / 2
    page.mouse.move(start_x, start_y)
    page.mouse.down()
    page.mouse.move(start_x + delta_x, start_y, steps=10)
    page.mouse.up()
    page.wait_for_timeout(500)
    after = read_editor_tables_state(page)["tables"][table_index]
    return {"before": before, "after": after}


def dispatch_table_cell_mouse_event(
    page: Page,
    event_type: str,
    row: int,
    column: int,
    table_index: int = 0,
) -> None:
    page.evaluate(
        """
        ({ eventType, tableIndex, row, column }) => {
            const table = document.querySelectorAll('#editorLayer [class*="table_container"]')[tableIndex];
            if (!table) throw new Error(`table ${tableIndex} not found`);
            const cell = table.querySelector(`[data-cell="${row - 1}-${column - 1}"]`);
            if (!cell) throw new Error(`cell ${row}-${column} not found`);
            const rect = cell.getBoundingClientRect();
            const eventInit = {
                bubbles: true,
                cancelable: true,
                composed: true,
                view: window,
                button: eventType === 'contextmenu' ? 2 : 0,
                buttons: eventType === 'contextmenu' ? 2 : 1,
                clientX: rect.x + rect.width / 2,
                clientY: rect.y + rect.height / 2,
            };
            cell.dispatchEvent(new MouseEvent(eventType, eventInit));
        }
        """,
        {"eventType": event_type, "tableIndex": table_index, "row": row, "column": column},
    )


def double_click_cell(page: Page, row: int, column: int, table_index: int = 0) -> None:
    rect = get_table_cell_rect(page, row=row, column=column, table_index=table_index)
    page.mouse.move(rect["centerX"], rect["centerY"])
    page.mouse.dblclick(rect["centerX"], rect["centerY"])
    dispatch_table_cell_mouse_event(page, "mouseover", row=row, column=column, table_index=table_index)
    dispatch_table_cell_mouse_event(page, "click", row=row, column=column, table_index=table_index)
    page.evaluate(
        """
        ({ tableIndex, row, column }) => {
            const table = document.querySelectorAll('#editorLayer [class*="table_container"]')[tableIndex];
            if (!table) throw new Error(`table ${tableIndex} not found`);
            const cell = table.querySelector(`[data-cell="${row - 1}-${column - 1}"]`);
            if (!cell) throw new Error(`cell ${row}-${column} not found`);
            const rect = cell.getBoundingClientRect();
            cell.dispatchEvent(new MouseEvent('dblclick', {
                bubbles: true,
                cancelable: true,
                composed: true,
                view: window,
                detail: 2,
                button: 0,
                buttons: 0,
                clientX: rect.x + rect.width / 2,
                clientY: rect.y + rect.height / 2,
            }));
        }
        """,
        {"tableIndex": table_index, "row": row, "column": column},
    )


def wait_for_cell_editing_surface(page: Page) -> None:
    try:
        page.wait_for_function(
            """
            () => {
                const active = document.activeElement;
                if (!active) return false;
                if (active.matches('textarea, input, [contenteditable="true"]')) return true;
                return Boolean(active.closest('#editorLayer [class*="table_container"]'));
            }
            """,
            timeout=5_000,
        )
    except Exception as exc:
        debug = page.evaluate(
            """
            () => {
                const active = document.activeElement;
                const table = document.querySelector('#editorLayer [class*="table_container"]');
                const rect = table ? table.getBoundingClientRect() : null;
                const center = rect ? {
                    x: rect.x + rect.width / 2,
                    y: rect.y + rect.height / 2,
                } : null;
                const elementsAtCenter = center
                    ? document.elementsFromPoint(center.x, center.y).slice(0, 8).map((node) => ({
                        tag: node.tagName,
                        className: String(node.className || ''),
                        text: String(node.innerText || node.textContent || '').slice(0, 80),
                    }))
                    : [];
                return {
                    active: active ? {
                        tag: active.tagName,
                        className: String(active.className || ''),
                        id: active.id || '',
                        text: String(active.innerText || active.textContent || '').slice(0, 120),
                    } : null,
                    elementsAtCenter,
                    tableHtml: table ? table.outerHTML.slice(0, 1500) : null,
                };
            }
            """
        )
        raise AssertionError(f"Режим редактирования ячейки не активировался: {debug}") from exc


def type_cell_text(page: Page, text: str) -> None:
    page.keyboard.type(text)


def set_cell_text(page: Page, row: int, column: int, text: str, table_index: int = 0) -> None:
    single_click_cell(page, row=row, column=column, table_index=table_index)
    double_click_cell(page, row=row, column=column, table_index=table_index)
    wait_for_cell_editing_surface(page)
    type_cell_text(page, text)
    page.keyboard.press("Escape")
    state = read_editor_tables_state(page)
    table = state["tables"][table_index]
    wait_for_editor_table(page, rows=table["rows"], columns=table["columns"])


def fill_table_cells(
    page: Page,
    values: list[tuple[int, int, str]],
    table_index: int = 0,
) -> None:
    for row, column, text in values:
        set_cell_text(page, row=row, column=column, text=text, table_index=table_index)


def read_table_text_matrix(page: Page, table_index: int = 0) -> list[list[str]]:
    state = read_editor_tables_state(page)
    assert len(state["tables"]) > table_index, f"Таблица #{table_index} не найдена: {state}"
    return [[cell["text"] for cell in row["cells"]] for row in state["tables"][table_index]["rowData"]]


def assert_table_shape(page: Page, rows: int, columns: int, table_index: int = 0) -> dict[str, Any]:
    state = wait_for_editor_table(page, rows=rows, columns=columns)
    assert len(state["tables"]) > table_index, f"Таблица #{table_index} не найдена: {state}"
    table = state["tables"][table_index]
    assert table["rows"] == rows, f"Ожидали {rows} строк, получили {table['rows']}: {state}"
    assert table["columns"] == columns, f"Ожидали {columns} столбцов, получили {table['columns']}: {state}"
    return table


def assert_table_visible_cells(page: Page, visible_cells: int, table_index: int = 0) -> dict[str, Any]:
    state = read_editor_tables_state(page)
    assert len(state["tables"]) > table_index, f"Таблица #{table_index} не найдена: {state}"
    table = state["tables"][table_index]
    assert table["visibleCells"] == visible_cells, (
        f"Ожидали {visible_cells} видимых ячеек, получили {table['visibleCells']}: {state}"
    )
    return table


def assert_cell_text(
    page: Page,
    row: int,
    column: int,
    expected_text: str,
    table_index: int = 0,
) -> None:
    page.wait_for_function(
        """
        ({ tableIndex, row, column, expectedText }) => {
            const tables = Array.from(document.querySelectorAll('#editorLayer [class*="table_container"]'));
            const table = tables[tableIndex];
            if (!table) return false;
            const rowNode = Array.from(table.querySelectorAll('[class*="table_row"]'))[row - 1];
            if (!rowNode) return false;
            const cells = Array.from(rowNode.children).filter((node) => {
                if (!(node instanceof HTMLElement)) return false;
                if (!node.className || !String(node.className).includes('cell')) return false;
                const rect = node.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            });
            const cell = cells[column - 1];
            if (!cell) return false;
            const content = cell.querySelector('.cell-content, [class*="cell-content"], textarea, input, [contenteditable="true"]');
            const value = content && 'value' in content && content.value !== undefined
                ? String(content.value)
                : String((content || cell).innerText || (content || cell).textContent || '');
            return value.includes(expectedText);
        }
        """,
        arg={"tableIndex": table_index, "row": row, "column": column, "expectedText": expected_text},
        timeout=10_000,
    )


def assert_table_cell_texts(
    page: Page,
    expected_values: list[tuple[int, int, str]],
    table_index: int = 0,
) -> None:
    for row, column, expected_text in expected_values:
        assert_cell_text(page, row=row, column=column, expected_text=expected_text, table_index=table_index)
