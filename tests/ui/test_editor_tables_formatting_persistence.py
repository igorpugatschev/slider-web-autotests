"""Regression coverage for the table fixes delivered by tasks 27102 and 28396."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import allure
import pytest
from playwright.sync_api import (
    Page,
    Playwright,
    expect,
)
from pptx import Presentation

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.editor_tables_helpers import (
    assert_cell_text,
    create_table,
    double_click_cell,
    read_editor_tables_state,
    read_table_text_matrix,
    resize_table_right_handle,
    select_table_cell_range,
    set_cell_text,
    single_click_cell,
    wait_for_cell_editing_surface,
    wait_for_editor_table,
)
from tests.test_pptx_import_fidelity import _convert_pptx
from config.settings import BASE_URL, DATA_DIR
from utils.json_loader import load_json
from utils.api_steps import authorized_post


BRUSH_ICON_PATH_PREFIX = "M2 5V3C2"

BASE_TEMPLATE_REQUESTS = {
    1765: "create_from_template_1765.json",
    1766: "create_from_template_1766.json",
    1767: "create_from_template_1767.json",
    1768: "create_from_template_1768.json",
    1251: "create_from_template_1251.json",
}


def _contrast_ratio(foreground: str, background: str) -> float:
    def channels(value: str) -> tuple[int, int, int]:
        return tuple(int(part.strip()) for part in value.removeprefix("rgb(").removesuffix(")").split(",")[:3])

    def luminance(value: str) -> float:
        linear = []
        for channel in channels(value):
            normalized = channel / 255
            linear.append(normalized / 12.92 if normalized <= 0.04045 else ((normalized + 0.055) / 1.055) ** 2.4)
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _create_from_base_template(api_client, auth_token: str, template_id: int) -> int:
    payload = load_json(DATA_DIR / "presentation_requests" / BASE_TEMPLATE_REQUESTS[template_id])
    response = authorized_post(api_client, "/api/rest_presentation", auth_token, headers={"Content-Type": "application/json", "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={template_id}"}, json=payload)
    assert response.status_code == 200, response.text
    presentation_id = response.json().get("presentation_id")
    assert presentation_id, response.json()
    return int(presentation_id)


def _table_cell_contrasts(page: Page) -> list[float]:
    colors = page.locator('#editorLayer [data-cell]').evaluate_all(
        "nodes => nodes.slice(0, 4).map(node => { const s=getComputedStyle(node); return [s.color, s.backgroundColor]; })"
    )
    return [_contrast_ratio(foreground, background) for foreground, background in colors]


BRANDED_CHROMIUM_CANDIDATES = {
    "chrome": (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "google-chrome",
        "google-chrome-stable",
    ),
    "yandex": (
        "/Applications/Yandex.app/Contents/MacOS/Yandex",
        r"C:\Users\Public\Yandex\YandexBrowser\Application\browser.exe",
        "yandex-browser",
        "yandex-browser-stable",
    ),
    "edge": (
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "microsoft-edge",
        "microsoft-edge-stable",
    ),
}


def _resolve_branded_browser_executable(browser_brand: str) -> Path | None:
    configured = os.getenv(f"QA_BROWSER_{browser_brand.upper()}_EXECUTABLE")
    candidates = ([configured] if configured else []) + list(
        BRANDED_CHROMIUM_CANDIDATES[browser_brand]
    )
    for candidate in candidates:
        executable = Path(candidate)
        if executable.is_file():
            return executable
        resolved = shutil.which(candidate)
        if resolved:
            return Path(resolved)
    return None


@pytest.fixture(scope="function")
def editor_tables_task_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_tables_editor(page: Page, ui_base_url: str, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


def _chart_table_item(payload: dict) -> dict:
    return next(
        item
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
        if item.get("type") == "chart" and item.get("chartType") == "table"
    )


def _chart_table_items(payload: dict) -> list[dict]:
    return [
        item
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
        if item.get("type") == "chart" and item.get("chartType") == "table"
    ]


def _chart_table_data(payload: dict) -> dict:
    value = _chart_table_item(payload)["chartData"]
    return json.loads(value) if isinstance(value, str) else value


def _has_chart_table(payload: dict) -> bool:
    return any(
        item.get("type") == "chart" and item.get("chartType") == "table"
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
    )


def _native_table_dimensions(payload: dict) -> list[list[tuple[int, int]]]:
    dimensions: list[list[tuple[int, int]]] = []
    for slide in payload.get("slides", []):
        slide_dimensions = []
        for item in slide.get("items", []):
            if item.get("type") != "chart" or item.get("chartType") != "table":
                continue
            chart_data = item.get("chartData", {})
            if isinstance(chart_data, str):
                chart_data = json.loads(chart_data)
            values = chart_data.get("data", {}).get("values", [])
            slide_dimensions.append(
                (len(values), max((len(row) for row in values), default=0))
            )
        dimensions.append(slide_dimensions)
    return dimensions


def _export_pptx(page: Page, path: Path) -> None:
    export_button = page.get_by_test_id("export-btn")
    expect(export_button).to_have_count(1)
    export_button.click(trial=True)
    export_button.click()
    save_pptx = page.get_by_text("Сохранить PPTX", exact=True)
    expect(save_pptx).to_have_count(1)
    with page.expect_download(timeout=60_000) as download_info:
        save_pptx.click()
    download_info.value.save_as(path)


def _row_heights(page: Page) -> list[float]:
    table = read_editor_tables_state(page)["tables"][0]
    return [row["cells"][0]["rect"]["height"] for row in table["rowData"]]


def _font_size_input(page: Page):
    control = page.locator('#editContent input[class*="input_number_min"]:visible')
    expect(control).to_have_count(1)
    return control


def _open_alignment_menu(page: Page) -> None:
    trigger = page.get_by_role("menuitem", name="Toggle text align", exact=True)
    expect(trigger).to_have_count(1)
    trigger.click()


def _open_text_style_menu(page: Page) -> None:
    trigger = page.get_by_role("menuitem", name="Text style", exact=True)
    expect(trigger).to_have_count(1)
    trigger.click()


def _focus_table_cell_toolbar(page: Page, row: int = 1, column: int = 1) -> None:
    for _ in range(2):
        single_click_cell(page, row=row, column=column)
        try:
            page.get_by_role("menuitem", name="Text style", exact=True).wait_for(
                state="visible", timeout=1_500
            )
            return
        except Exception:
            continue
    raise AssertionError("Панель инструментов выбранной ячейки таблицы не появилась")


def _open_style_settings(page: Page) -> None:
    target = page.get_by_text("Настройки стиля", exact=True).filter(visible=True)
    expect(target).to_have_count(1)
    target.click()


def _table_cell_values(payload: dict) -> list[list[dict]]:
    return _chart_table_data(payload)["data"]["values"]


def _table_cell_text(payload: dict, *, row: int, column: int) -> str:
    return _cell_plain_text(_table_cell_values(payload)[row - 1][column - 1])


def _cell_plain_text(cell: dict) -> str:
    value = cell.get("value", {})
    displayed = value.get("m")
    raw = value.get("v", "")
    value_text = str(displayed if displayed not in (None, "") else raw)
    templates = cell.get("customFormat", {}).get("label", {}).get("templates", [])
    if not templates:
        return value_text.strip().replace("\u200b", "")
    rendered = "\n".join(
        f"{template.get('before', '')}"
        f"{'' if template.get('hideValue') else value_text}"
        f"{template.get('after', '')}"
        for template in templates
    )
    return rendered.strip().replace("\u200b", "")


def _select_quick_palette_color(page: Page, color_key: str) -> None:
    option = page.get_by_role("radio", name=f"Select color {color_key}", exact=True)
    expect(option).to_have_count(1)
    option.click()


def _open_quick_color(page: Page, label: str) -> None:
    toolbar = page.get_by_role("toolbar")
    label_node = toolbar.get_by_text(label, exact=True)
    expect(label_node).to_have_count(1)
    bubble = label_node.locator("..").locator(".color_bubble")
    expect(bubble).to_have_count(1)
    bubble.click()


def _click_format_painter_button(page: Page) -> None:
    button = page.locator(
        f'#editContent:visible:has(> svg path[d^="{BRUSH_ICON_PATH_PREFIX}"])'
    )
    expect(button).to_have_count(1)
    button.click(trial=True)
    button.click()


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.story("changing font size grows rows and does not shrink below their floors")
def test_editor_table_font_resize_grows_rows_and_restores_floor(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=2, columns=1)
    initial_heights = _row_heights(authed_page)
    initial_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        _has_chart_table,
        description="созданная таблица сохранена до изменения размера шрифта",
    )
    initial_model_heights = _chart_table_data(initial_payload)["data"]["rows"]["sizes"]

    select_table_cell_range(authed_page, 1, 1, 2, 1)
    font_size = _font_size_input(authed_page)
    font_size.fill("54")
    font_size.press("Enter")

    authed_page.wait_for_function(
        """
        initial => {
            const rows = Array.from(document.querySelectorAll('#editorLayer [class*="table_row"]'));
            return rows.length === initial.length && rows.every((row, index) => {
                const cell = Array.from(row.children).find(node => String(node.className || '').includes('cell'));
                return cell && cell.getBoundingClientRect().height > initial[index] + 10;
            });
        }
        """,
        arg=initial_heights,
        timeout=10_000,
    )
    grown_heights = _row_heights(authed_page)
    assert all(after > before + 10 for before, after in zip(initial_heights, grown_heights))

    font_size = _font_size_input(authed_page)
    font_size.fill("12")
    font_size.press("Enter")
    authed_page.wait_for_function(
        """
        initial => {
            const rows = Array.from(document.querySelectorAll('#editorLayer [class*="table_row"]'));
            return rows.length === initial.length && rows.every((row, index) => {
                const cell = Array.from(row.children).find(node => String(node.className || '').includes('cell'));
                if (!cell) return false;
                const height = cell.getBoundingClientRect().height;
                return height >= initial[index] - 1 && height <= initial[index] + 2;
            });
        }
        """,
        arg=initial_heights,
        timeout=10_000,
    )
    restored_heights = _row_heights(authed_page)
    assert all(after >= before - 1 for before, after in zip(initial_heights, restored_heights))

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: _has_chart_table(payload)
        and all(
            size >= initial_model_heights[index] - 1
            for index, size in enumerate(
                _chart_table_data(payload)["data"]["rows"]["sizes"]
            )
        ),
        description="после уменьшения шрифта размеры строк сохранены не ниже исходных floors",
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "28556")
@allure.story("разные размеры шрифта в одной строке участвуют в расчёте высоты")
def test_editor_table_mixed_cell_fonts_fit_after_resize_and_reload(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=1, columns=2)
    set_cell_text(authed_page, row=1, column=1, text="small")
    set_cell_text(authed_page, row=1, column=2, text="BIG")
    initial_height = _row_heights(authed_page)[0]
    prepared = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: "small" in json.dumps(payload, ensure_ascii=False)
        and "BIG" in json.dumps(payload, ensure_ascii=False),
        description="mixed-cell fixture сохранена",
    )
    chart_data = _chart_table_data(prepared)
    label = chart_data["data"]["values"][0][1].setdefault(
        "customFormat", {}
    ).setdefault("label", {})
    label.setdefault("font", {})["size"] = 48
    _chart_table_item(prepared)["chartData"] = json.dumps(
        chart_data, ensure_ascii=False
    )
    set_presentation_json(
        api_client, auth_token, editor_tables_task_presentation, prepared
    )
    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=1, columns=2)

    authed_page.wait_for_function(
        """
        initial => {
            const row = document.querySelector('#editorLayer [class*="table_row"]');
            return row && row.getBoundingClientRect().height > initial + 10;
        }
        """,
        arg=initial_height,
        timeout=10_000,
    )
    resize_table_right_handle(authed_page, delta_x=-120)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: "small" in json.dumps(payload, ensure_ascii=False)
        and "BIG" in json.dumps(payload, ensure_ascii=False)
        and float(
            _chart_table_data(payload)["data"]["values"][0][1]
            .get("customFormat", {})
            .get("label", {})
            .get("font", {})
            .get("size", 0)
        )
        == 48,
        description="разные размеры шрифта ячеек сохранены",
    )
    assert "BIG" in json.dumps(persisted, ensure_ascii=False)
    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=1, columns=2)
    assert read_table_text_matrix(authed_page)[0] == ["small", "BIG"]
    assert _row_heights(authed_page)[0] > initial_height + 10
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.story("clearing a populated cell persists an empty value after reload")
def test_editor_table_clears_cell_value_and_persists_after_reload(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    set_cell_text(authed_page, row=1, column=1, text="Delete me")
    assert_cell_text(authed_page, row=1, column=1, expected_text="Delete me")

    double_click_cell(authed_page, row=1, column=1)
    wait_for_cell_editing_surface(authed_page)
    editable = authed_page.locator(".template-editable-element:visible")
    expect(editable).to_have_count(1)
    editable.select_text()
    editable.press("Backspace")
    expect(editable).to_have_text("")
    authed_page.keyboard.press("Escape")

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: _has_chart_table(payload)
        and _cell_plain_text(_table_cell_values(payload)[0][0]) == "",
        description="очищенное значение ячейки сохранено как пустое",
    )
    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=2, columns=2)
    assert read_table_text_matrix(authed_page)[0][0] == ""
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.story("pasted HTML-looking content remains literal cell text")
def test_editor_table_pasted_html_is_literal_text_after_reload(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    literal = "<b>Literal & safe</b>"
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=1, columns=1)
    double_click_cell(authed_page, row=1, column=1)
    wait_for_cell_editing_surface(authed_page)
    editable = authed_page.locator(".template-editable-element:visible")
    expect(editable).to_have_count(1)
    authed_page.evaluate(
        """
        text => {
            const target = document.querySelector('.template-editable-element');
            if (!target) throw new Error('active table cell editor not found');
            const data = new DataTransfer();
            data.setData('text/plain', text);
            target.dispatchEvent(new ClipboardEvent('paste', {
                clipboardData: data,
                bubbles: true,
                cancelable: true,
            }));
        }
        """,
        literal,
    )
    expect(editable).to_contain_text(literal)
    expect(editable.locator("b")).to_have_count(0)
    editable.press("ArrowLeft")
    authed_page.keyboard.press("Escape")

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: _has_chart_table(payload)
        and _cell_plain_text(_table_cell_values(payload)[0][0]) == literal,
        description="HTML-подобная строка сохранена как literal text",
    )
    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=1, columns=1)
    assert read_table_text_matrix(authed_page) == [[literal]]
    assert authed_page.locator('#editorLayer [data-cell="0-0"] b').count() == 0
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.story("cell edit participates in undo, redo and persistence")
def test_editor_table_cell_edit_undo_redo_persists(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    value = "Undo redo table value"
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=1, columns=1)
    set_cell_text(authed_page, row=1, column=1, text=value)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: _has_chart_table(payload)
        and _cell_plain_text(_table_cell_values(payload)[0][0]) == value,
        description="значение ячейки сохранено до undo",
    )

    authed_page.keyboard.press("ControlOrMeta+Z")
    authed_page.wait_for_function(
        """() => {
            const cell = document.querySelector('#editorLayer [data-cell="0-0"]');
            return cell && !String(cell.innerText || cell.textContent || '').replace(/\u200b/g, '').trim();
        }""",
        timeout=10_000,
    )
    authed_page.keyboard.press("ControlOrMeta+Y")
    assert_cell_text(authed_page, row=1, column=1, expected_text=value)

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: _has_chart_table(payload)
        and _cell_plain_text(_table_cell_values(payload)[0][0]) == value,
        description="redo-значение ячейки сохранено",
    )
    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=1, columns=1)
    assert read_table_text_matrix(authed_page) == [[value]]
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.story("quick formatting applies to the whole table and persists")
def test_editor_table_quick_formatting_whole_table_persists(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    presentation = get_presentation_json(
        api_client, auth_token, editor_tables_task_presentation
    )
    presentation.setdefault("colors", {}).update(
        {"accent2": "#1A2B3C", "accent3": "#DDEEFF"}
    )
    set_presentation_json(
        api_client, auth_token, editor_tables_task_presentation, presentation
    )
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    select_table_cell_range(authed_page, 1, 1, 2, 2)

    for label in ("Жирный", "Курсив"):
        select_table_cell_range(authed_page, 1, 1, 2, 2)
        _open_text_style_menu(authed_page)
        authed_page.get_by_role("menuitemcheckbox", name=label, exact=True).click()

    select_table_cell_range(authed_page, 1, 1, 2, 2)
    _open_alignment_menu(authed_page)
    authed_page.get_by_role("menuitemradio", name="По правому краю", exact=True).click()
    select_table_cell_range(authed_page, 1, 1, 2, 2)
    _open_alignment_menu(authed_page)
    authed_page.get_by_role("menuitemradio", name="По нижнему краю", exact=True).click()

    select_table_cell_range(authed_page, 1, 1, 2, 2)
    font_size = _font_size_input(authed_page)
    font_size.fill("28")
    font_size.press("Enter")

    select_table_cell_range(authed_page, 1, 1, 2, 2)
    _open_quick_color(authed_page, "Текст")
    _select_quick_palette_color(authed_page, "accent2")
    authed_page.keyboard.press("Escape")
    select_table_cell_range(authed_page, 1, 1, 2, 2)
    _open_quick_color(authed_page, "Фон")
    _select_quick_palette_color(authed_page, "accent3")
    authed_page.keyboard.press("Escape")

    def selected_range_has_format(payload: dict) -> bool:
        if not _has_chart_table(payload):
            return False
        values = _table_cell_values(payload)
        for cell in (cell for row in values for cell in row):
            custom = cell.get("customFormat", {})
            label = custom.get("label", {})
            font = label.get("font", {})
            text_color = label.get("color", {}).get("colors", [{}])[0].get("value")
            background = custom.get("background", {}).get("colors", [{}])[0].get("value")
            if not (
                font.get("weight") == "bold"
                and font.get("style") == "italic"
                and float(font.get("size", 0)) > 20
                and label.get("align") == "right"
                and label.get("vAlign") == "bottom"
                and str(text_color).upper() == "#1A2B3C"
                and str(background).upper() == "#DDEEFF"
            ):
                return False
        return True

    try:
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            editor_tables_task_presentation,
            selected_range_has_format,
            description="формат всей таблицы сохранён",
        )
    except AssertionError as exc:
        actual = _table_cell_values(
            get_presentation_json(
                api_client, auth_token, editor_tables_task_presentation
            )
        )
        raise AssertionError(
            f"{exc}; actual cells={json.dumps([actual[0][0], actual[0][1], actual[1][0]], ensure_ascii=False)}"
        ) from exc
    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=2, columns=2)
    persisted = get_presentation_json(
        api_client, auth_token, editor_tables_task_presentation
    )
    assert selected_range_has_format(persisted)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.story("first edit of an empty aligned cell creates a valid visible caret anchor")
@pytest.mark.parametrize(
    ("alignment_label", "expected_align"),
    [
        pytest.param("По центру", "center", id="empty-center-aligned-cell"),
        pytest.param("По правому краю", "right", id="empty-right-aligned-cell"),
    ],
)
def test_editor_table_empty_aligned_cell_has_valid_caret_anchor(
    authed_page: Page,
    ui_base_url,
    editor_tables_task_presentation,
    alignment_label: str,
    expected_align: str,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=1, columns=1)
    single_click_cell(authed_page, row=1, column=1)
    _open_alignment_menu(authed_page)
    option = authed_page.get_by_role("menuitemradio", name=alignment_label, exact=True)
    expect(option).to_have_count(1)
    option.click()

    double_click_cell(authed_page, row=1, column=1)
    wait_for_cell_editing_surface(authed_page)
    caret = authed_page.evaluate(
        """
        expectedAlign => {
            const editable = document.querySelector('.template-editable-element');
            const selection = window.getSelection();
            if (!editable || !selection || selection.rangeCount !== 1) return null;
            const range = selection.getRangeAt(0);
            return {
                expectedAlign,
                actualAlign: getComputedStyle(editable).textAlign,
                collapsed: selection.isCollapsed,
                placeholder: Boolean(editable.querySelector('[data-empty-placeholder="true"]')),
                anchorIsEditable: range.startContainer === editable,
                anchorOffset: range.startOffset,
                childCount: editable.childNodes.length,
            };
        }
        """,
        expected_align,
    )
    assert caret is not None
    assert caret["actualAlign"] == expected_align
    assert caret["collapsed"] is True
    assert caret["placeholder"] is True
    assert caret["anchorIsEditable"] is True
    assert caret["anchorOffset"] == caret["childCount"]
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "28396")
@allure.story("quick menu reports top as the actual default vertical alignment")
def test_editor_table_default_vertical_alignment_is_top_in_quick_menu(
    authed_page: Page,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=1, columns=1)
    single_click_cell(authed_page, row=1, column=1)
    _open_alignment_menu(authed_page)

    top = authed_page.get_by_role("menuitemradio", name="По верхнему краю", exact=True)
    middle = authed_page.get_by_role("menuitemradio", name="По середине", exact=True)
    expect(top).to_have_attribute("aria-checked", "true")
    expect(middle).to_have_attribute("aria-checked", "false")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "28396")
@allure.story("underline is applied to a cell and survives persistence reload")
def test_editor_table_underline_persists_after_reload(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=1, columns=1)
    single_click_cell(authed_page, row=1, column=1)
    _open_text_style_menu(authed_page)
    underline = authed_page.get_by_role("menuitemcheckbox", name="Подчеркивание", exact=True)
    expect(underline).to_have_attribute("aria-checked", "false")
    underline.click()
    authed_page.keyboard.press("Escape")
    double_click_cell(authed_page, row=1, column=1)
    wait_for_cell_editing_surface(authed_page)
    authed_page.keyboard.type("Underline QA")
    authed_page.keyboard.press("Escape")

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: _has_chart_table(payload)
        and _chart_table_data(payload)["data"]["values"][0][0]
        .get("customFormat", {})
        .get("label", {})
        .get("decoration")
        == "underline",
        description="underline ячейки сохранён в chartData",
    )

    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=1, columns=1)
    _focus_table_cell_toolbar(authed_page)
    _open_text_style_menu(authed_page)
    expect(
        authed_page.get_by_role("menuitemcheckbox", name="Подчеркивание", exact=True)
    ).to_have_attribute("aria-checked", "true")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "28396")
@allure.story("a new table uses the table theme color instead of the chart theme color")
def test_editor_table_uses_own_global_font_color(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    payload = get_presentation_json(
        api_client, auth_token, editor_tables_task_presentation
    )
    fonts = payload.setdefault("fonts", {})
    table_font = dict(fonts.get("table") or {})
    chart_font = dict(fonts.get("chart") or {})
    table_font["color"] = "#FF00AA"
    chart_font["color"] = "#00AA55"
    fonts["table"] = table_font
    fonts["chart"] = chart_font
    set_presentation_json(
        api_client, auth_token, editor_tables_task_presentation, payload
    )

    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=1, columns=1)
    cell = authed_page.locator('#editorLayer [data-cell="0-0"]')
    expect(cell).to_have_css("color", "rgb(255, 0, 170)")
    assert cell.evaluate("node => getComputedStyle(node).color") != "rgb(0, 170, 85)"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "28680")
@allure.story("legacy chart text tokens retain their saved colors after reload")
def test_editor_legacy_table_text_colors_survive_theme_migration(
    authed_page: Page, api_client, auth_token, ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=2, columns=1)
    set_cell_text(authed_page, row=1, column=1, text="DARK")
    set_cell_text(authed_page, row=2, column=1, text="LIGHT")
    payload = wait_for_presentation_json(
        authed_page, api_client, auth_token, editor_tables_task_presentation,
        _has_chart_table, description="таблица сохранена до миграции",
    )
    table = _chart_table_item(payload)
    data = _chart_table_data(payload)
    data["themeColors"] = {"dk1": "#111111", "tx1": "#EEEEEE"}
    for row, token in zip(data["data"]["values"], ("dk1", "tx1")):
        row[0].setdefault("customFormat", {}).setdefault("label", {})[
            "color"
        ] = {"type": "solid", "colors": [{"value": token, "light": 0}]}
    table["chartData"] = json.dumps(data, ensure_ascii=False)
    table.pop("version", None)
    set_presentation_json(api_client, auth_token, editor_tables_task_presentation, payload)

    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=2, columns=1)
    assert read_table_text_matrix(authed_page) == [["DARK"], ["LIGHT"]]
    colors = authed_page.locator('#editorLayer [data-cell]').evaluate_all(
        "nodes => nodes.map(node => getComputedStyle(node).color)"
    )
    assert colors == ["rgb(17, 17, 17)", "rgb(238, 238, 238)"]
    set_cell_text(authed_page, row=1, column=1, text="-EDIT")
    saved = wait_for_presentation_json(
        authed_page, api_client, auth_token, editor_tables_task_presentation,
        lambda current: _chart_table_item(current).get("version") == 1,
        description="изменённая таблица сохранена с новой версией",
    )
    migrated = _chart_table_item(saved)
    migrated_data = json.loads(migrated["chartData"])
    assert migrated["version"] == 1
    assert [row[0]["customFormat"]["label"]["color"]["colors"][0]["value"]
            for row in migrated_data["data"]["values"]] == ["#111111", "#EEEEEE"]
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "28396")
@allure.story("legacy semantic bg1 is shown as the resolved HEX color")
def test_editor_legacy_bg1_table_color_is_resolved_in_side_menu(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=2, columns=1)
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda current: any(
            item.get("chartType") == "table"
            for slide in current.get("slides", [])
            for item in slide.get("items", [])
        ),
        description="созданная таблица сохранена",
    )
    table_item = _chart_table_item(payload)
    chart_data = _chart_table_data(payload)
    for row in chart_data["data"]["values"]:
        for cell in row:
            background = cell.setdefault("customFormat", {}).setdefault(
                "background", {"type": "solid", "colors": []}
            )
            background["colors"] = [
                {"value": "bg1", "light": 0},
                {"value": "bg1", "light": 0},
            ]
    alternating = chart_data["data"].setdefault("webAlternatingRows", {})
    alternating["enabled"] = False
    alternating["oddColor"] = {
        "type": "solid",
        "colors": [{"value": "bg1", "light": 0}, {"value": "bg1", "light": 0}],
    }
    alternating["evenColor"] = {
        "type": "solid",
        "colors": [{"value": "bg1", "light": 0}, {"value": "bg1", "light": 0}],
    }
    table_item["chartData"] = json.dumps(chart_data, ensure_ascii=False)
    set_presentation_json(
        api_client, auth_token, editor_tables_task_presentation, payload
    )

    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=2, columns=1)
    single_click_cell(authed_page, row=1, column=1)
    toolbar = authed_page.get_by_role("toolbar")
    expect(toolbar).to_have_count(1)
    side_menu_trigger = toolbar.locator('[class*="right_button"]')
    expect(side_menu_trigger).to_have_count(1)
    side_menu_trigger.click()
    color_inputs = authed_page.locator('input[class*="color_option_hex"]:visible')
    expect(color_inputs.first).to_be_visible(timeout=10_000)
    values = color_inputs.evaluate_all("nodes => nodes.map(node => node.value)")
    assert "BG1" not in values
    assert "FFFFFF" in values
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.label("source_task", "28396")
@allure.story("side menu enables and disables alternating row colors persistently")
def test_editor_table_alternating_rows_toggle_persists_both_modes(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=3, columns=2)
    single_click_cell(authed_page, row=1, column=1)
    toolbar = authed_page.get_by_role("toolbar")
    side_menu_trigger = toolbar.locator('[class*="right_button"]')
    expect(side_menu_trigger).to_have_count(1)
    side_menu_trigger.click()

    alternating = authed_page.get_by_label("Чередующийся", exact=True)
    expect(alternating).to_have_count(1)
    expect(alternating).to_have_attribute("aria-pressed", "true")

    def alternating_enabled(payload: dict) -> bool:
        if not _has_chart_table(payload):
            return False
        config = _chart_table_data(payload)["data"].get("webAlternatingRows", {})
        return bool(
            config.get("enabled")
            and config.get("oddColor", {}).get("colors")
            and config.get("evenColor", {}).get("colors")
        )

    try:
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            editor_tables_task_presentation,
            alternating_enabled,
            description="чередующийся режим и обе строки цветов сохранены",
        )
    except AssertionError as exc:
        actual = _chart_table_data(
            get_presentation_json(
                api_client, auth_token, editor_tables_task_presentation
            )
        )["data"].get("webAlternatingRows")
        raise AssertionError(f"{exc}; webAlternatingRows={actual!r}") from exc
    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=3, columns=2)
    assert alternating_enabled(
        get_presentation_json(api_client, auth_token, editor_tables_task_presentation)
    )

    single_click_cell(authed_page, row=1, column=1)
    toolbar = authed_page.get_by_role("toolbar")
    toolbar.locator('[class*="right_button"]').click()
    solid = authed_page.get_by_label("Цвет", exact=True)
    expect(solid).to_have_count(1)
    solid.click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: _has_chart_table(payload)
        and not _chart_table_data(payload)["data"].get("webAlternatingRows", {}).get("enabled"),
        description="возврат к сплошному цвету сохранён",
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.label("source_task", "28396")
@allure.story("global table style updates an existing native table live")
def test_editor_global_table_font_size_updates_existing_table_and_persists(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    set_cell_text(authed_page, row=1, column=1, text="Global table style")
    cell = authed_page.locator('#editorLayer [data-cell="0-0"]')
    initial_size = float(
        cell.evaluate("node => parseFloat(getComputedStyle(node).fontSize)")
    )

    settings = authed_page.locator('[data-modal-type="settings"]')
    expect(settings).to_have_count(1)
    settings.click(trial=True)
    settings.click()
    _open_style_settings(authed_page)
    settings_page = authed_page.locator(".setting-page")
    expect(settings_page).to_be_visible(timeout=10_000)
    table_preview = settings_page.get_by_text("Пример таблицы:", exact=True)
    expect(table_preview).to_have_count(1)
    table_preview.click()

    font_size = settings_page.locator('input[type="number"]:visible')
    expect(font_size).to_have_count(1)
    font_size.fill("31")
    font_size.press("Enter")
    settings_page.get_by_role("button", name="Сохранить", exact=True).click()
    settings_page.get_by_role("button", name="Назад", exact=True).click()
    expect(settings_page).to_be_hidden()
    wait_for_editor_table(authed_page, rows=2, columns=2)

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda payload: float(payload.get("fonts", {}).get("table", {}).get("fontSize", 0))
        == 63,
        description="глобальный размер шрифта таблицы сохранён",
    )
    cell = authed_page.locator('#editorLayer [data-cell="0-0"]')
    live_size = float(cell.evaluate("node => parseFloat(getComputedStyle(node).fontSize)"))
    assert live_size > initial_size + 4

    authed_page.reload(wait_until="domcontentloaded")
    wait_for_editor_table(authed_page, rows=2, columns=2)
    restored_size = float(
        authed_page.locator('#editorLayer [data-cell="0-0"]').evaluate(
            "node => parseFloat(getComputedStyle(node).fontSize)"
        )
    )
    assert abs(restored_size - live_size) <= 1
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.label("source_task", "28396")
@allure.story("format painter copies native table style but not data")
def test_editor_table_format_painter_copies_style_without_cell_data(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        _has_chart_table,
        description="исходная таблица format painter сохранена",
    )
    source = _chart_table_item(payload)
    source_id = int(source["id"])
    source["left"] = 100
    source["top"] = 260
    source["width"] = 700
    authed_page.goto(f"{ui_base_url}/dashboard", wait_until="domcontentloaded")
    set_presentation_json(
        api_client, auth_token, editor_tables_task_presentation, payload
    )
    open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_tables_task_presentation}",
    )
    wait_for_editor_table(authed_page, rows=2, columns=2)
    create_table(authed_page, rows=2, columns=2)
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        lambda current: len(_chart_table_items(current)) == 2,
        description="обе UI-созданные таблицы format painter сохранены",
    )
    slide = payload["slides"][0]
    source, target = _chart_table_items(payload)
    source_id = int(source["id"])
    target_id = int(target["id"])
    source["left"] = 100
    target["left"] = 1050
    source["top"] = target["top"] = 260
    source["width"] = target["width"] = 700

    source_data = json.loads(source["chartData"])
    target_data = json.loads(target["chartData"])
    for row_index, row in enumerate(source_data["data"]["values"]):
        for column_index, cell in enumerate(row):
            cell["value"] = {"v": f"SOURCE-{row_index}-{column_index}", "m": ""}
            cell["customFormat"] = {
                "background": {
                    "type": "solid",
                    "colors": [
                        {"value": "#AA1122", "light": 0, "alpha": 55},
                        {"value": "#AA1122", "light": 0},
                    ],
                },
                "label": {
                    "font": {"size": 29, "weight": "bold", "family": "Arial"},
                    "color": {
                        "type": "solid",
                        "colors": [
                            {"value": "#223344", "light": 0},
                            {"value": "#223344", "light": 0},
                        ],
                    },
                },
                "border": {
                    "all": {
                        "width": 2,
                        "dash": [0, 0],
                        "color": {
                            "type": "solid",
                            "colors": [
                                {"value": "#123456", "light": 0, "alpha": 35},
                                {"value": "#123456", "light": 0},
                            ],
                        },
                    }
                },
            }
    for row_index, row in enumerate(target_data["data"]["values"]):
        for column_index, cell in enumerate(row):
            cell["value"] = {"v": f"TARGET-{row_index}-{column_index}", "m": ""}
            cell["customFormat"] = {
                "background": {
                    "type": "solid",
                    "colors": [
                        {"value": "#00AA55", "light": 0},
                        {"value": "#00AA55", "light": 0},
                    ],
                },
                "label": {"font": {"size": 14, "weight": "normal"}},
                "border": {
                    "all": {
                        "width": 1,
                        "dash": [0, 0],
                        "color": {
                            "type": "solid",
                            "colors": [
                                {"value": "#000000", "light": 0},
                                {"value": "#000000", "light": 0},
                            ],
                        },
                    }
                },
            }
    source["chartData"] = json.dumps(source_data, ensure_ascii=False)
    target["chartData"] = json.dumps(target_data, ensure_ascii=False)
    slide["maxLayer"] = max(int(slide.get("maxLayer", 0)), 2)
    authed_page.goto(f"{ui_base_url}/dashboard", wait_until="domcontentloaded")
    set_presentation_json(
        api_client, auth_token, editor_tables_task_presentation, payload
    )

    def prepared_format_painter_tables(current: dict) -> bool:
        try:
            by_id = {
                int(item["id"]): json.loads(item["chartData"])
                for item in _chart_table_items(current)
            }
            return (
                by_id[source_id]["data"]["values"][0][0]["value"]["v"]
                == "SOURCE-0-0"
                and by_id[target_id]["data"]["values"][0][0]["value"]["v"]
                == "TARGET-0-0"
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return False

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        prepared_format_painter_tables,
        description="контрольные данные обеих таблиц сохранены до format painter",
    )

    open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_tables_task_presentation}",
    )
    source_node = authed_page.locator(
        f'#editorLayer #item_parent[data-type="chart"][data-id="{source_id}"]'
    )
    target_node = authed_page.locator(
        f'#editorLayer #item_parent[data-type="chart"][data-id="{target_id}"]'
    )
    expect(source_node).to_be_visible(timeout=15_000)
    expect(target_node).to_be_visible(timeout=15_000)
    source_node.click(trial=True)
    source_node.click()
    _click_format_painter_button(authed_page)
    expect(authed_page.locator("#boardContainer")).to_have_class(
        re.compile(r"brush-cursor-mode")
    )
    target_node.click(trial=True)
    target_node.click()

    def target_has_source_style_and_own_data(current: dict) -> bool:
        try:
            target_item = next(
                item
                for slide_item in current.get("slides", [])
                for item in slide_item.get("items", [])
                if int(item.get("id", -1)) == target_id
            )
            data = json.loads(target_item["chartData"])
            cells = data["data"]["values"]
            return all(
                cell.get("value", {}).get("v")
                == f"TARGET-{row_index}-{column_index}"
                and cell.get("customFormat", {})
                    .get("background", {})
                    .get("colors", [{}])[0]
                    .get("value")
                == ("accent5" if row_index % 2 == 0 else "bg1")
                and cell.get("customFormat", {})
                .get("label", {})
                .get("font", {})
                .get("size")
                == 29
                and cell.get("customFormat", {})
                .get("border", {})
                .get("all", {})
                .get("color", {})
                .get("colors", [{}])[0]
                .get("alpha")
                == 35
                for row_index, row in enumerate(cells)
                for column_index, cell in enumerate(row)
            )
        except (KeyError, StopIteration, TypeError, ValueError, json.JSONDecodeError):
            return False

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        target_has_source_style_and_own_data,
        description="format painter перенёс стиль таблицы без данных",
        timeout_ms=10_000,
    )
    authed_page.reload(wait_until="domcontentloaded")
    assert target_has_source_style_and_own_data(
        get_presentation_json(
            api_client, auth_token, editor_tables_task_presentation
        )
    )
    assert_editor_health(authed_page, failures, console)


@pytest.mark.parametrize("browser_brand", ["chrome", "yandex", "edge"])
@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.label("source_task", "28396")
@allure.story("branded Chromium table edit and persistence smoke")
def test_editor_table_edit_persists_in_supported_branded_browser(
    browser_brand: str,
    playwright: Playwright,
    authed_page: Page,
    auth_storage_state,
    browser_context_args,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
) -> None:
    executable = _resolve_branded_browser_executable(browser_brand)
    if executable is None:
        pytest.skip(f"{browser_brand}: брендированный браузер не установлен")

    _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    create_table(authed_page, rows=2, columns=2)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_tables_task_presentation,
        _has_chart_table,
        description="таблица подготовлена для branded smoke",
    )
    authed_page.goto(f"{ui_base_url}/dashboard", wait_until="domcontentloaded")

    browser = playwright.chromium.launch(
        executable_path=str(executable),
        headless=True,
    )
    context = browser.new_context(
        **browser_context_args,
        storage_state=auth_storage_state,
    )
    page = context.new_page()
    try:
        failures, console = _open_tables_editor(
            page, ui_base_url, editor_tables_task_presentation
        )
        wait_for_editor_table(page, rows=2, columns=2)
        expected_text = f"BRANDED-{browser_brand.upper()}"
        set_cell_text(page, row=1, column=1, text=expected_text)
        wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            editor_tables_task_presentation,
            lambda payload: _table_cell_text(payload, row=1, column=1)
            == expected_text,
            description=f"{browser_brand}: изменение ячейки сохранено",
        )
        page.reload(wait_until="domcontentloaded")
        wait_for_editor_table(page, rows=2, columns=2)
        assert_cell_text(page, row=1, column=1, expected_text=expected_text)
        assert_editor_health(page, failures, console)
    finally:
        context.close()
        browser.close()


@allure.feature("Editor tables")
@allure.label("source_task", "27102")
@allure.label("source_task", "28396")
@allure.story("real multi-table presentation survives PPTX round-trip")
def test_editor_real_multi_table_presentation_survives_pptx_roundtrip(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    editor_tables_task_presentation,
    tmp_path: Path,
) -> None:
    source_payload = get_presentation_json(api_client, auth_token, 2867)
    expected_dimensions = _native_table_dimensions(source_payload)
    assert expected_dimensions == [[(11, 5)], [(3, 6), (3, 6), (3, 6)]]

    set_presentation_json(
        api_client,
        auth_token,
        editor_tables_task_presentation,
        source_payload,
    )
    failures, console = _open_tables_editor(
        authed_page, ui_base_url, editor_tables_task_presentation
    )
    wait_for_editor_table(authed_page, rows=11, columns=5)

    exported = tmp_path / "t27102-real-tables-exported.pptx"
    _export_pptx(authed_page, exported)
    exported_presentation = Presentation(str(exported))
    exported_dimensions = [
        [
            (len(shape.table.rows), len(shape.table.columns))
            for shape in slide.shapes
            if shape.has_table
        ]
        for slide in exported_presentation.slides
    ]
    assert exported_dimensions == expected_dimensions

    converted = _convert_pptx(api_client, auth_token, exported)
    assert _native_table_dimensions(converted) == expected_dimensions
    assert_editor_health(authed_page, failures, console)


@pytest.mark.parametrize("template_id", sorted(BASE_TEMPLATE_REQUESTS))
@allure.feature("Editor tables")
@allure.label("source_task", "28680")
@allure.story("table text contrast remains readable across base templates")
def test_editor_table_text_contrast_matrix_across_base_templates(
    authed_page: Page,
    api_client,
    auth_token,
    ui_base_url,
    template_id: int,
) -> None:
    presentation_id = _create_from_base_template(api_client, auth_token, template_id)
    try:
        failures, console = _open_tables_editor(authed_page, ui_base_url, presentation_id)
        create_table(authed_page, rows=2, columns=2)
        set_cell_text(authed_page, row=1, column=1, text=f"T{template_id}")
        set_cell_text(authed_page, row=2, column=2, text="Контраст")
        before = _table_cell_contrasts(authed_page)
        assert before and min(before) >= 3.0, f"Недостаточный контраст template={template_id}: {before}"
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            presentation_id,
            _has_chart_table,
            description=f"таблица сохранена для template={template_id}",
        )
        authed_page.reload(wait_until="domcontentloaded")
        persisted = get_presentation_json(api_client, auth_token, presentation_id)
        assert _has_chart_table(persisted), f"Таблица не сохранилась после reload template={template_id}"
        assert_editor_health(authed_page, failures, console)
    finally:
        delete_presentation(api_client, auth_token, presentation_id)
