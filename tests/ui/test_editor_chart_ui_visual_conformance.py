"""Регрессия визуального и интерактивного контракта UI диаграмм (29062)."""

from __future__ import annotations

import io
import os
from pathlib import Path

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_content_tool,
    click_first_chart_variant,
    open_editor,
    place_pending_item_on_board,
)
from tests.ui.helpers.editor_entry import editor_url
from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document
pytestmark = pytest.mark.ui

SLOW = 60_000
CHART_ITEM = '#editorLayer #item_parent[data-type="chart"]'
DATA_BUTTON = 'button[aria-label="Данные"]'
TYPE_BUTTON = 'button[aria-label="Сменить тип диаграммы"]'
CREATE_BUTTON = 'button[aria-label="Создать диаграмму"]'
LAYERS_BUTTON = '[role="button"][aria-label="Переместить слой"]'
TYPE_DIALOG = 'section[role="dialog"]'
CATEGORY = '[class*="charts_category"]'
POPOVER = '[class*="typeDialog"] [class*="popover"]'
TOOLBAR = '[role="toolbar"]'
BASELINE_DIR = Path(__file__).parent / "visual_baselines" / "editor_chart_ui"
UPDATE_BASELINES = os.getenv("SLIDER_UPDATE_VISUAL_BASELINES") == "1"
MAX_CHANGED_PIXEL_RATIO = 0.01
MAX_MEAN_CHANNEL_DELTA = 4.0
PIXEL_CHANNEL_DELTA = 12
STABLE_SCREENSHOT_STYLE = """
*, *::before, *::after {
  animation-delay: 0s !important;
  animation-duration: 0s !important;
  caret-color: transparent !important;
  transition-delay: 0s !important;
  transition-duration: 0s !important;
}
[role="tooltip"] {
  display: none !important;
  visibility: hidden !important;
}
"""


@pytest.fixture
def chart_29062_page(browser, browser_context_args, auth_storage_state, ui_base_url, api_client, auth_token):
    context = browser.new_context(**browser_context_args, storage_state=auth_storage_state)
    page = context.new_page()
    document = None
    try:
        document = create_ui_document(page, ui_base_url, api_client, auth_token)
        failures, console = open_editor(page, editor_url(ui_base_url, document.id))
        click_content_tool(page, "chart")
        click_first_chart_variant(page)
        place_pending_item_on_board(page)
        chart = page.locator(CHART_ITEM).first
        chart.wait_for(state="visible", timeout=SLOW)
        chart.click()
        expect(page.locator(TOOLBAR).filter(has=page.locator(DATA_BUTTON))).to_have_count(1)
        assert_editor_health(page, failures, console)
        yield page
    finally:
        context.close()
        if document:
            dispose_ui_document(document)


def _open_type_dialog(page) -> None:
    page.locator(TYPE_BUTTON).click()
    dialog = page.locator(TYPE_DIALOG)
    dialog.wait_for(state="visible", timeout=SLOW)
    expect(page.get_by_text("Выберите нужную диаграмму под запрос", exact=False).first).to_be_visible()


def _require_visual_chromium(browser_name: str) -> None:
    if browser_name != "chromium" or os.getenv("SLIDER_QA_CHROMIUM_EXECUTABLE"):
        pytest.skip("Visual baseline нормализован для штатного Chromium")


def _image_diff_metrics(expected: Image.Image, actual: Image.Image) -> tuple[float, float]:
    width_delta = abs(expected.width - actual.width)
    height_delta = abs(expected.height - actual.height)
    assert width_delta <= 2 and height_delta <= 2, (
        f"Размер screenshot изменился: expected={expected.size}, actual={actual.size}"
    )
    if expected.size != actual.size:
        size = (max(expected.width, actual.width), max(expected.height, actual.height))
        normalized = []
        for image in (expected, actual):
            canvas = Image.new("RGB", size, image.convert("RGB").getpixel((0, 0)))
            canvas.paste(image.convert("RGB"), (0, 0))
            normalized.append(canvas)
        expected, actual = normalized
    diff = ImageChops.difference(expected.convert("RGBA"), actual.convert("RGBA"))
    pixels = list(diff.get_flattened_data())
    changed = sum(1 for pixel in pixels if max(pixel[:3]) > PIXEL_CHANNEL_DELTA)
    mean_delta = sum(sum(pixel[:3]) for pixel in pixels) / (len(pixels) * 3)
    return changed / (expected.width * expected.height), mean_delta


def _assert_visual_baseline(
    locator,
    baseline_name: str,
    *,
    mask=None,
    max_changed_pixel_ratio=MAX_CHANGED_PIXEL_RATIO,
    max_mean_channel_delta=MAX_MEAN_CHANNEL_DELTA,
) -> None:
    locator.page.evaluate("document.fonts.ready")
    previous = None
    actual_bytes = None
    for _ in range(10):
        current = locator.screenshot(
            animations="disabled",
            caret="hide",
            mask=mask or [],
            mask_color="#E6E7EA",
            scale="css",
            style=STABLE_SCREENSHOT_STYLE,
        )
        if current == previous:
            actual_bytes = current
            break
        if previous is not None:
            previous_image = Image.open(io.BytesIO(previous))
            current_image = Image.open(io.BytesIO(current))
            if previous_image.size == current_image.size:
                ratio, mean_delta = _image_diff_metrics(previous_image, current_image)
                if ratio <= 0.001 or mean_delta <= 0.5:
                    actual_bytes = current
                    break
        previous = current
        locator.page.wait_for_timeout(100)
    assert actual_bytes is not None, f"{baseline_name}: render state не стабилизировался"

    baseline_path = BASELINE_DIR / f"{baseline_name}.png"
    if UPDATE_BASELINES:
        BASELINE_DIR.mkdir(parents=True, exist_ok=True)
        baseline_path.write_bytes(actual_bytes)
        return
    assert baseline_path.is_file(), (
        f"Нет baseline {baseline_path}; создание требует review и "
        "SLIDER_UPDATE_VISUAL_BASELINES=1"
    )
    ratio, mean_delta = _image_diff_metrics(
        Image.open(baseline_path),
        Image.open(io.BytesIO(actual_bytes)),
    )
    assert ratio <= max_changed_pixel_ratio or mean_delta <= max_mean_channel_delta, (
        f"{baseline_name}: changed_pixel_ratio={ratio:.6f}, "
        f"mean_channel_delta={mean_delta:.3f}"
    )


def test_data_button_keeps_toolbar_visible(chart_29062_page):
    """AC3.4: кнопка «Данные» отражает открытие и закрытие панели."""
    page = chart_29062_page
    page.locator(DATA_BUTTON).click()

    expect(page.locator(TOOLBAR).filter(has=page.locator(DATA_BUTTON))).to_have_count(1)
    expect(page.locator(DATA_BUTTON)).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".jss_textarea").first).to_be_visible(timeout=SLOW)

    page.locator(DATA_BUTTON).click()
    expect(page.get_by_text("Данные диаграммы", exact=True).first).to_be_hidden(timeout=SLOW)
    expect(page.locator(DATA_BUTTON)).to_have_attribute("aria-pressed", "false")


def test_layers_menu_font_weight_and_active_background(chart_29062_page):
    """VIS-04: начертание пунктов и активное состояние кнопки слоёв."""
    page = chart_29062_page
    layers = page.locator(LAYERS_BUTTON)
    expect(layers).to_be_visible()
    layers.click()

    style = layers.evaluate(
        """el => {
            const s = getComputedStyle(el);
            return {
                bg: s.backgroundColor,
                expanded: el.getAttribute('aria-expanded'),
                outline: s.outlineStyle,
            };
        }"""
    )
    assert style == {
        "bg": "rgba(0, 91, 255, 0.07)",
        "expanded": "true",
        "outline": "none",
    }

    for label in ("Самый верх", "Выше", "Ниже", "Самый низ", "Показать слои"):
        item = page.get_by_role("menuitem").filter(has_text=label)
        expect(item).to_be_visible()
        expect(item).to_have_css("font-weight", "400")


def test_combined_chart_label_fits_one_line(chart_29062_page):
    """VIS-05: все категории помещаются в одну строку после увеличения макета."""
    page = chart_29062_page
    _open_type_dialog(page)

    baseline = page.locator(CATEGORY).filter(has_text="Гистограммы").first
    baseline.wait_for(state="visible", timeout=SLOW)
    expected = baseline.evaluate("el => el.getBoundingClientRect().height")

    combined = page.locator(CATEGORY).filter(has_text="Комбинированная").first
    expect(combined).to_be_visible()
    actual = combined.evaluate("el => el.getBoundingClientRect().height")
    assert actual <= expected, f"VIS-05: Комбинированная {actual}px > {expected}px"


def test_type_dialog_width_matches_figma(chart_29062_page):
    """VIS-06: ширина поп-апа соответствует обновлённому макету Figma."""
    page = chart_29062_page
    _open_type_dialog(page)

    popover = page.locator(POPOVER).first
    expect(popover).to_be_visible()
    width = popover.evaluate("el => el.getBoundingClientRect().width")
    assert abs(width - 728) <= 1, f"VIS-06: popover width={width}px, Figma=728px"


def test_toolbar_buttons_use_theme_tokens(chart_29062_page):
    """VIS-01: кнопки toolbar оформлены theme-токенами, без стиля color picker."""
    page = chart_29062_page
    data = page.locator(DATA_BUTTON)
    style = data.evaluate("el => { const s = getComputedStyle(el); return { bg: s.backgroundColor, color: s.color, radius: s.borderRadius }; }")
    assert style["bg"] in {"rgba(0, 0, 0, 0)", "transparent"}, f"VIS-01 фон кнопки: {style}"
    assert style["color"] == "rgb(26, 26, 27)", f"VIS-01 цвет кнопки: {style}"

    copy_format = page.locator(
        f'{TOOLBAR} [aria-label="Копировать формат"], {TOOLBAR} [title="Копировать формат"]'
    ).first
    expect(copy_format).to_be_visible()
    copy_style = copy_format.evaluate(
        "el => { const s = getComputedStyle(el); return { bg: s.backgroundColor, shadow: s.boxShadow }; }"
    )
    assert copy_style["bg"] in {"rgba(0, 0, 0, 0)", "transparent"}, f"VIS-01 фон «Копировать формат»: {copy_style}"
    assert copy_style["shadow"] == "none", f"VIS-01 тень «Копировать формат»: {copy_style}"


def test_type_dialog_uses_theme_fill_and_radius(chart_29062_page):
    """VIS-02: заливка и радиус поп-апа берутся из theme-токенов, а не белый фон."""
    page = chart_29062_page
    _open_type_dialog(page)

    dialog = page.locator(TYPE_DIALOG)
    style = dialog.evaluate(
        "el => { const s = getComputedStyle(el); return { bg: s.backgroundColor, radius: s.borderRadius }; }"
    )
    assert style["bg"] in {"rgba(242, 243, 245, 0.96)", "rgba(26, 26, 27, 0.96)"}, f"VIS-02 заливка: {style}"
    assert style["radius"] == "40px", f"VIS-02 радиус: {style}"


def test_data_panel_exposes_declared_controls(chart_29062_page):
    """VIS-03: панель «Данные диаграммы» содержит заголовок и штатные кнопки."""
    page = chart_29062_page
    page.locator(DATA_BUTTON).click()

    expect(page.get_by_text("Данные диаграммы", exact=True).first).to_be_visible(timeout=SLOW)
    expect(page.get_by_text("Загрузить файл", exact=False).first).to_be_visible(timeout=SLOW)
    expect(page.locator(".jss_textarea").first).to_be_visible(timeout=SLOW)


def test_toolbar_tooltips_keyboard_and_target_sizes(chart_29062_page):
    """AC1.2–1.3: кнопки доступны, имеют тултипы и клавиатурный порядок."""
    page = chart_29062_page
    buttons = page.locator(TOOLBAR).get_by_role("button")
    labels = buttons.evaluate_all(
        "nodes => nodes.map(el => el.getAttribute('aria-label')).filter(Boolean)"
    )
    assert labels == [
        "Данные",
        "Сменить тип диаграммы",
        "Создать диаграмму",
        "Перевести диаграмму",
        "Переместить слой",
        "Копировать формат",
        "Больше возможностей",
    ]

    for label in labels:
        button = page.get_by_role("button", name=label)
        expect(button).to_be_enabled()
        size = button.evaluate(
            "el => ({width:el.getBoundingClientRect().width,height:el.getBoundingClientRect().height})"
        )
        assert size["width"] >= 24 and size["height"] >= 24, f"{label}: {size}"
        button.hover()
        expect(page.get_by_role("tooltip").last).to_have_text(label, timeout=3_000)
        page.mouse.move(5, 5)

    data = page.get_by_role("button", name="Данные")
    data.focus()
    expect(page.get_by_role("tooltip").last).to_have_text("Данные", timeout=3_000)
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement?.getAttribute('aria-label')") == (
        "Сменить тип диаграммы"
    )


def test_chart_catalog_scrollbar_disclosures_and_alignment(chart_29062_page):
    """AC2.1: каталог имеет внутренний скролл, стрелки и отступы по макету."""
    page = chart_29062_page
    click_content_tool(page, "chart")

    category = page.get_by_text("Гистограммы", exact=True).first
    expect(category).to_be_visible(timeout=SLOW)
    category_panel = category.locator(
        'xpath=ancestor::div[contains(@class, "popover__buttons")]'
    ).first
    metrics = category_panel.evaluate(
        """el => {
            const r = el.getBoundingClientRect();
            const p = el.parentElement.getBoundingClientRect();
            return {
                scrollHeight: el.scrollHeight,
                clientHeight: el.clientHeight,
                scrollbarGutter: getComputedStyle(el).scrollbarGutter,
                leftGap: r.x - p.x,
                rightGap: p.right - r.right,
            };
        }"""
    )
    assert metrics["scrollHeight"] > metrics["clientHeight"]
    assert metrics["scrollbarGutter"] == "stable"
    assert metrics["leftGap"] >= 12 and metrics["rightGap"] >= 12
    assert category_panel.locator("button:has(svg)").count() > 0

    combined = page.get_by_text("Комбинированная", exact=True).first
    box = combined.evaluate(
        "el => ({height:el.getBoundingClientRect().height,scrollWidth:el.scrollWidth,clientWidth:el.clientWidth})"
    )
    assert box["height"] <= 48
    assert box["scrollWidth"] <= box["clientWidth"]


def test_type_dialog_requires_explicit_close(chart_29062_page):
    """AC2.2–2.3: modal не закрывается вне области и закрывается крестиком."""
    page = chart_29062_page
    _open_type_dialog(page)
    dialog = page.get_by_role("dialog", name="Смена типа диаграммы")

    page.mouse.click(5, 5)
    expect(dialog).to_be_visible()
    close = dialog.get_by_role("button", name="Закрыть")
    expect(close).to_be_visible()
    close.click()
    expect(dialog).to_be_hidden(timeout=SLOW)


def test_csv_upload_applies_selected_range(chart_29062_page):
    """AC3.5: CSV проходит выбор диапазона и вставку данных в таблицу."""
    page = chart_29062_page
    page.locator(DATA_BUTTON).click()
    page.get_by_text("Загрузить файл", exact=False).first.click()
    dialog = page.get_by_role("dialog").last
    expect(dialog.get_by_text("Загрузить файл", exact=True)).to_be_visible(timeout=SLOW)
    dialog.locator('input[type="file"]').set_input_files(
        {
            "name": "qa-chart-data.csv",
            "mimeType": "text/csv",
            "buffer": b"Category,Value\nA,10\nB,20\n",
        }
    )

    first = dialog.locator('td[data-x="0"][data-y="0"]').first
    last = dialog.locator('td[data-x="1"][data-y="2"]').first
    expect(first).to_be_visible(timeout=SLOW)
    first.click()
    page.keyboard.down("Shift")
    last.click()
    page.keyboard.up("Shift")

    insert = dialog.get_by_role("button", name="Вставить данные")
    expect(insert).to_be_enabled()
    insert.click()
    merge_insert = dialog.get_by_role("button", name="Вставить данные")
    expect(merge_insert).to_be_visible(timeout=SLOW)
    merge_insert.click()
    expect(dialog).to_be_hidden(timeout=SLOW)
    for value in ("A", "B", "10", "20"):
        expect(page.get_by_text(value, exact=True).first).to_be_visible()


def test_create_chart_dialog_states(chart_29062_page):
    """AC4.1: окно создания имеет prompt, disabled state и явное закрытие."""
    page = chart_29062_page
    page.locator(CREATE_BUTTON).click()
    dialog = page.get_by_role("dialog").last
    expect(dialog.get_by_text("Создать диаграмму", exact=True)).to_be_visible(timeout=SLOW)
    prompt = dialog.get_by_placeholder(
        "Опишите задачу для создания диаграммы или перетащите файлы..."
    )
    generate = dialog.get_by_role("button", name="Генерировать")
    expect(prompt).to_be_visible()
    expect(generate).to_be_disabled()
    prompt.fill("Диаграмма продаж по двум категориям")
    expect(generate).to_be_enabled()
    dialog.get_by_role("button", name="Закрыть").click()
    expect(dialog).to_be_hidden(timeout=SLOW)


def test_type_dialog_category_list_aligned_with_header(chart_29062_page):
    """VIS-08: левый край списка категорий совпадает с левым краем заголовка."""
    page = chart_29062_page
    _open_type_dialog(page)

    header = page.get_by_text("Смена типа диаграммы", exact=False).first
    category = page.locator(CATEGORY).first
    expect(header).to_be_visible()
    expect(category).to_be_visible()
    header_x = header.evaluate("el => el.getBoundingClientRect().x")
    category_x = category.evaluate("el => el.getBoundingClientRect().x")
    assert abs(header_x - category_x) <= 1, f"VIS-08: header x={header_x}, list x={category_x}"


def test_chart_controls_preserve_geometry_across_desktop_viewports(chart_29062_page):
    """AC5.2: toolbar и type dialog не обрезаются на рабочих desktop viewport."""
    page = chart_29062_page
    for width, height in ((1366, 768), (1440, 900), (1728, 900)):
        page.set_viewport_size({"width": width, "height": height})
        toolbar = page.locator(TOOLBAR).filter(has=page.locator(DATA_BUTTON))
        expect(toolbar).to_be_visible()
        toolbar_box = toolbar.bounding_box()
        assert toolbar_box is not None
        assert 350 <= toolbar_box["width"] <= 365
        assert 35.9 <= toolbar_box["height"] <= 38.1
        assert toolbar_box["x"] >= 0
        assert toolbar_box["x"] + toolbar_box["width"] <= width

        _open_type_dialog(page)
        dialog = page.get_by_role("dialog", name="Смена типа диаграммы")
        dialog_box = dialog.bounding_box()
        assert dialog_box is not None
        assert 748 <= dialog_box["width"] <= 752
        assert 622 <= dialog_box["height"] <= 625
        assert dialog_box["x"] >= 0 and dialog_box["y"] >= 0
        assert dialog_box["x"] + dialog_box["width"] <= width
        assert dialog_box["y"] + dialog_box["height"] <= height
        dialog.get_by_role("button", name="Закрыть").click()
        expect(dialog).to_be_hidden(timeout=SLOW)


def test_pool1_toolbar_and_layers_visual_baseline(chart_29062_page, browser_name):
    """AC5.1 / Pool 1: toolbar и раскрытое меню слоёв защищены baseline."""
    _require_visual_chromium(browser_name)
    page = chart_29062_page
    toolbar = page.locator(TOOLBAR).filter(has=page.locator(DATA_BUTTON))
    _assert_visual_baseline(
        toolbar,
        "pool1-toolbar-default",
        max_changed_pixel_ratio=0.10,
        max_mean_channel_delta=6,
    )

    page.locator(LAYERS_BUTTON).click()
    menu = page.get_by_role("menuitem").first.locator(
        "xpath=ancestor::div[count(.//*[@role='menuitem']) >= 5][1]"
    )
    expect(menu).to_be_visible()
    _assert_visual_baseline(menu, "pool1-layers-open")


def test_pool2_chart_catalog_visual_baseline(chart_29062_page, browser_name):
    """AC5.1 / Pool 2: каталог диаграмм защищён baseline."""
    _require_visual_chromium(browser_name)
    page = chart_29062_page
    click_content_tool(page, "chart")
    category = page.get_by_text("Гистограммы", exact=True).first
    expect(category).to_be_visible(timeout=SLOW)
    catalog = category.locator(
        'xpath=ancestor::div[contains(@class, "popover_wrapper")][1]'
    )
    _assert_visual_baseline(catalog, "pool2-chart-catalog")


def test_pool2_change_type_dialog_visual_baseline(chart_29062_page, browser_name):
    """AC5.1 / Pool 2: окно смены типа защищено baseline."""
    _require_visual_chromium(browser_name)
    page = chart_29062_page
    _open_type_dialog(page)
    _assert_visual_baseline(
        page.get_by_role("dialog", name="Смена типа диаграммы"),
        "pool2-change-type-dialog",
    )


def test_pool3_data_and_upload_visual_baseline(chart_29062_page, browser_name):
    """AC5.1 / Pool 3: панель данных и upload dialog защищены baseline."""
    _require_visual_chromium(browser_name)
    page = chart_29062_page
    page.locator(DATA_BUTTON).click()
    panel = page.get_by_role("region", name="Данные диаграммы")
    expect(panel).to_be_visible(timeout=SLOW)
    _assert_visual_baseline(
        panel,
        "pool3-data-panel",
        mask=[panel.locator("table").first],
    )

    page.get_by_text("Загрузить файл", exact=False).first.click()
    upload = page.get_by_role("dialog").last
    expect(upload.get_by_text("Загрузить файл", exact=True)).to_be_visible(timeout=SLOW)
    _assert_visual_baseline(upload, "pool3-upload-dialog")


def test_pool4_create_dialog_visual_baseline(chart_29062_page, browser_name):
    """AC5.1 / Pool 4: окно создания диаграммы защищено baseline."""
    _require_visual_chromium(browser_name)
    page = chart_29062_page
    page.locator(CREATE_BUTTON).click()
    dialog = page.get_by_role("dialog").last
    expect(dialog.get_by_text("Создать диаграмму", exact=True)).to_be_visible(timeout=SLOW)
    _assert_visual_baseline(dialog, "pool4-create-dialog")
