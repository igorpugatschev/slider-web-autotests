"""Массовое изменение элементов на слайде (задача 28590).

Oracle из карточки Bitrix 28590 «WEB. Массовое изменение элементов на слайде»:
(1) быстрое меню мультивыбора: изменение цвета (заливка, обводка, цвет текста)
    применяется ко всем выделенным объектам и сохраняется после снятия выделения;
(2) расширенное боковое меню: изменение шрифта и типографики применяется ко всем
    выделенным объектам и сохраняется;
(3) для комбинации «фигура с текстом + фигура с текстом» меню показывает
    инструменты работы с текстом.

Пользовательский сценарий: выделить две фигуры с текстом, применить массовое
изменение из быстрого или бокового меню, снять выделение и убедиться, что
изменение применено ко всем выделенным фигурам и не откатилось.

Source refs кандидата t_28590_to_stage@9369c1af:
  src/components/Items/GroupItemMenu.tsx — быстрое меню мультивыбора:
    updateShapeGroupFillColor (backgroundColor для всех выделенных фигур),
    updateShapeGroupBorderColor (stroke.color), changeTextGroupProperty (цвет и
    кегль текста фигур с текстом);
  src/components/Editor/SideEditMenu/Items/textStyleTargets.ts —
    getSelectedTextStyleTargets(): шрифтовые правки применяются к выделенным
    фигурам, у которых есть текст;
  src/components/Editor/SideEditMenu/SideEditMenu.tsx — для groupShape при
    мультивыборе добавляются строки font/textAlign, заголовок меню «Фигуры»;
  src/components/Editor/SideEditMenu/Items/FontFamilyOption.tsx и
    FontWeightOption.tsx — групповая смена семейства (groupOperation
    updateFont по textStyleTargets) и начертания;
  src/components/Editor/SideEditMenu/Options/ColorPickerPanel.jsx — палитра
    доступна как role=radio с aria-label "Select color <ключ темы>".

Наблюдения по DOM кандидата (проверены пробами на olddev 9369c1af):
  - быстрое меню: `#editorLayer #editContent[style*="background"]` — три цветовые
    кнопки (индексы 0 заливка, 1 обводка, 2 цвет текста) и четвёртая — обёртка
    TextStyleTool с role=menuitem, кликается как цвет не должна;
  - все три кнопки открывают одну палитру темы из 11 radio-элементов
    ("Select color background|text|accent1..accent6|background2|text2|hlink");
  - боковое меню свойств закрыто по умолчанию и открывается правым кликом по
    слайду -> «Редактировать слайд» (Editor.jsx, onRightClickHandler);
    у панели «Шаблоны» такой же класс side_edit_menu, поэтому меню выбирается
    по заголовку «Фигуры»;
  - блок «Шрифт» бокового меню — SideMenuOption[title="Шрифт"]; внутри два
    CustomSelectOption-триггера ([class*='selectTrigger']): семейство и
    начертание, а список вариантов рендерится Tippy в body как
    div#dropdown-area div#dropdown-area span[title="<имя варианта>"];
  - у Manrope доступны начертания extraLight..extraBold (400 = "regular"),
    у Montserrat только "bold", поэтому для смены начертания семейство
    предварительно меняется на Manrope;
  - в боковом меню кегль — это input#editContent с min=1/max=99999.

Сценарий открывает собственный браузерный контекст и авторизуется через UI:
контекст из storage_state не отдаёт шапку редактора (страница схлопывается в
about:blank), поэтому здесь используется явный логин в том же контексте.
"""

from __future__ import annotations

import time

import allure
import pytest
from playwright.sync_api import Browser, Page, expect

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
)
from tests.ui.helpers.presentation_fixtures import _format_painter_presentation_json, _shape_item
from tests.ui.helpers.editor_entry import login, open_presentation

pytestmark = [
    pytest.mark.ui,
    pytest.mark.stage_delta,
]

SHAPE_A_ID = 4101
SHAPE_B_ID = 4102
ITEM_SELECTOR = '#editorLayer #item_parent[data-id="{item_id}"][data-inboard="1"]'
SELECTION_FRAME = "#editorLayer .selection"
QUICK_MENU_COLOR_BUBBLE = '#editorLayer #editContent[style*="background"]'
PALETTE_COLOR = '[role="radio"][aria-label="Select color {color_key}"]'
SIDE_MENU = "[class*='side_edit_menu']"
SIDE_MENU_TITLE = "Фигуры"
FONT_SIZE_INPUT = "input#editContent[min='1'][max='99999']"

INITIAL_FILL = "accent1"
INITIAL_BORDER = "accent3"
INITIAL_TEXT = "text"
FILL_TARGET = "accent2"
BORDER_TARGET = "accent1"
TEXT_TARGET = "accent3"

# Кегль в боковом меню показывается в пунктах, а хранится в пикселях:
# FontSizeInput (src/components/Editor/SideEditMenu/Options/Base/FontSizeInput.jsx)
# переводит введённое значение через PX_TO_PT_FACTOR = 2.04
# (src/utils/constants/items.ts): px = round(pt * 2.04).
FONT_SIZE_TARGET_PT = 48
FONT_SIZE_EXPECTED_PX = round(FONT_SIZE_TARGET_PT * 2.04)

# Шрифты: Manrope в конфиге продуктовых шрифтов имеет несколько начертаний,
# поэтому смена начертания проверяется после смены семейства на Manrope.
FONT_FAMILY_TARGET = "Manrope"
FONT_WEIGHT_TARGET_LABEL = "regular"
FONT_WEIGHT_TARGET_VALUE = "400"
FONT_BLOCK = "[title='Шрифт']"
SELECT_TRIGGER = "[class*='selectTrigger']"
SELECT_OPTION = "div#dropdown-area div#dropdown-area span[title='{label}']"

# Контрастные цвета темы: без них визуальная проверка заливки неоднозначна
# (accent2 в фикстуре почти белый).
THEME_COLORS = {
    "accent1": "#E3F261",
    "accent2": "#FF0000",
    "accent3": "#0000FF",
}


class BulkChangeNotApplied(AssertionError):
    """Массовое изменение не применилось ко всем выделенным объектам."""


def _shape(item_id: int, left: int, value: str) -> dict:
    return _shape_item(
        id=item_id,
        left=left,
        top=260,
        value=value,
        backgroundColor=INITIAL_FILL,
        stroke={"color": INITIAL_BORDER, "width": 2, "opacity": 1},
        color=INITIAL_TEXT,
        fontSize=36,
        textAlign="center",
    )


def _prepare_presentation(api_client, auth_token: str, shapes: list[dict]) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload = _format_painter_presentation_json()
    api = payload.get("api", payload)
    api.setdefault("colors", {}).update(THEME_COLORS)
    slide = api["slides"][0]
    slide["items"] = shapes
    slide["itemCount"] = len(shapes)
    slide["maxLayer"] = len(shapes)
    api["maxId"] = max(shape["id"] for shape in shapes)
    set_presentation_json(api_client, auth_token, presentation_id, api)
    return presentation_id


def _wait_for_selection_frames(page: Page, minimum: int, timeout_s: int = 30) -> int:
    """Дождаться рамок выделения.

    Для двух фигур редактор рисует три рамки (по рамке на элемент плюс рамка
    объединённого выделения), поэтому проверяется нижняя граница, а не точное
    количество.
    """
    deadline = time.monotonic() + timeout_s
    count = page.locator(SELECTION_FRAME).count()
    while time.monotonic() < deadline:
        count = page.locator(SELECTION_FRAME).count()
        if count >= minimum:
            return count
        page.wait_for_timeout(500)
    raise AssertionError(f"Ожидалось не менее {minimum} рамок выделения, найдено {count}")


def _select_shapes(page: Page, item_ids: list[int]) -> None:
    first = page.locator(ITEM_SELECTOR.format(item_id=item_ids[0]))
    expect(first.first).to_be_visible(timeout=30_000)
    first.first.click()
    page.wait_for_timeout(500)
    for item_id in item_ids[1:]:
        item = page.locator(ITEM_SELECTOR.format(item_id=item_id))
        expect(item.first).to_be_visible(timeout=30_000)
        item.first.click(modifiers=["Shift"])
        page.wait_for_timeout(500)
    _wait_for_selection_frames(page, len(item_ids))


def _deselect(page: Page) -> None:
    """Снять выделение и убедиться, что рамки выделения исчезли."""
    page.keyboard.press("Escape")
    page.wait_for_timeout(1_000)
    if page.locator(SELECTION_FRAME).count():
        board = page.locator("#colWrapperBoard")
        box = board.bounding_box()
        if box:
            board.click(position={"x": max(20, box["width"] - 60), "y": max(20, box["height"] - 60)})
        page.wait_for_timeout(1_000)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if page.locator(SELECTION_FRAME).count() == 0:
            return
        page.wait_for_timeout(500)
    raise AssertionError("Рамки выделения не исчезли после снятия выделения")


def _items(api_client, auth_token: str, presentation_id: int) -> list[dict]:
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    for slide in payload.get("slides") or []:
        if slide.get("items"):
            return slide["items"]
    return []


def _wait_for_items(
    api_client,
    auth_token: str,
    presentation_id: int,
    predicate,
    description: str,
    timeout_s: int = 90,
) -> list[dict]:
    deadline = time.monotonic() + timeout_s
    items: list[dict] = []
    while time.monotonic() < deadline:
        items = _items(api_client, auth_token, presentation_id)
        if predicate(items):
            return items
        time.sleep(1)
    raise BulkChangeNotApplied(
        f"{description}; фактическое состояние: "
        f"{[(i.get('id'), i.get('backgroundColor'), (i.get('stroke') or {}).get('color'), i.get('color'), i.get('fontSize')) for i in items]}"
    )


def _open_side_menu(page: Page) -> None:
    """Открыть боковое меню свойств.

    По умолчанию меню закрыто; открывается правым кликом по пустому месту
    слайда -> «Редактировать слайд» (Editor.jsx, onRightClickHandler).

    Точка правого клика перебирается: в правом нижнем углу доски лежит
    управление масштабом, контекстное меню по нему не открывается.
    """
    board = page.locator("#colWrapperBoard")
    expect(board).to_be_visible(timeout=30_000)
    box = board.bounding_box()
    assert box, "Не удалось получить размер доски слайда"
    width, height = box["width"], box["height"]
    candidates = [
        {"x": min(1300, width - 20), "y": min(800, height - 20)},
        {"x": width * 0.8, "y": height * 0.6},
        {"x": width * 0.5, "y": height * 0.85},
        {"x": width * 0.5, "y": height * 0.5},
    ]
    menu_item = page.get_by_text("Редактировать слайд", exact=True)
    for position in candidates:
        board.click(button="right", position=position)
        try:
            expect(menu_item.first).to_be_visible(timeout=5_000)
        except AssertionError:
            continue
        menu_item.first.click()
        expect(page.locator(SIDE_MENU).first).to_be_visible(timeout=20_000)
        page.wait_for_timeout(1_500)
        return
    raise AssertionError(
        "Контекстное меню слайда не открылось: пункт «Редактировать слайд» не найден"
    )


def _side_menu(page: Page):
    """Боковое меню свойств (у панели «Шаблоны» такой же класс)."""
    return page.locator(SIDE_MENU).filter(has_text=SIDE_MENU_TITLE)


def _quick_menu_color_bubbles(page: Page):
    return page.locator(QUICK_MENU_COLOR_BUBBLE)


def _pick_palette_color(page: Page, color_key: str) -> None:
    palette = page.locator(PALETTE_COLOR.format(color_key=color_key))
    expect(palette.first).to_be_visible(timeout=20_000)
    palette.first.click()
    page.wait_for_timeout(1_500)


def _close_palette(page: Page) -> None:
    page.keyboard.press("Escape")
    page.wait_for_timeout(1_000)


def _font_block(page: Page):
    """Блок «Шрифт» бокового меню (SideMenuOption[title="Шрифт"])."""
    return _side_menu(page).locator(FONT_BLOCK).first


def _pick_custom_select(page: Page, block, trigger_index: int, label: str) -> None:
    """Выбрать вариант CustomSelectOption: триггер в блоке, опция в Tippy-списке body."""
    trigger = block.locator(SELECT_TRIGGER).nth(trigger_index)
    expect(trigger).to_be_visible(timeout=30_000)
    trigger.click()
    option = page.locator(SELECT_OPTION.format(label=label)).first
    expect(option).to_be_visible(timeout=20_000)
    option.click()
    page.wait_for_timeout(1_500)


@allure.feature("Редактор: массовое изменение элементов на слайде")
@allure.story("массовое изменение семейства и начертания шрифта из бокового меню")
def test_bulk_font_family_and_weight_apply_to_all_selected_shapes(
    browser: Browser, api_client, auth_token, ui_base_url
) -> None:
    """Критерий 2: смена семейства и начертания применяется ко всем выделенным фигурам."""
    presentation_id = _prepare_presentation(
        api_client,
        auth_token,
        [_shape(SHAPE_A_ID, 260, "ТЕКСТ ПЕРВОЙ"), _shape(SHAPE_B_ID, 620, "ТЕКСТ ВТОРОЙ")],
    )
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id, settle_ms=3_000)
        _open_side_menu(page)
        _select_shapes(page, [SHAPE_A_ID, SHAPE_B_ID])

        font = _font_block(page)
        expect(font).to_be_visible(timeout=30_000)
        _pick_custom_select(page, font, 0, FONT_FAMILY_TARGET)

        items = _wait_for_items(
            api_client,
            auth_token,
            presentation_id,
            lambda rows: len(rows) == 2 and all(row.get("fontFamily") == FONT_FAMILY_TARGET for row in rows),
            "Семейство шрифта не применено ко всем выделенным фигурам",
        )
        assert [row.get("fontFamily") for row in items] == [FONT_FAMILY_TARGET, FONT_FAMILY_TARGET]

        _pick_custom_select(page, font, 1, FONT_WEIGHT_TARGET_LABEL)

        items = _wait_for_items(
            api_client,
            auth_token,
            presentation_id,
            lambda rows: len(rows) == 2
            and all(
                row.get("fontFamily") == FONT_FAMILY_TARGET
                and str(row.get("fontWeight")) == FONT_WEIGHT_TARGET_VALUE
                for row in rows
            ),
            "Начертание шрифта не применено ко всем выделенным фигурам",
        )
        assert [str(row.get("fontWeight")) for row in items] == [
            FONT_WEIGHT_TARGET_VALUE,
            FONT_WEIGHT_TARGET_VALUE,
        ]

        # Триггеры показывают выбранные значения, пока выделение удерживается.
        expect(font.locator(SELECT_TRIGGER).nth(0)).to_have_text(FONT_FAMILY_TARGET, timeout=20_000)
        expect(font.locator(SELECT_TRIGGER).nth(1)).to_have_text(FONT_WEIGHT_TARGET_LABEL, timeout=20_000)

        _deselect(page)
        rows = _items(api_client, auth_token, presentation_id)
        assert [row.get("fontFamily") for row in rows] == [FONT_FAMILY_TARGET, FONT_FAMILY_TARGET], (
            "После снятия выделения семейство шрифта откатилось"
        )
        assert [str(row.get("fontWeight")) for row in rows] == [
            FONT_WEIGHT_TARGET_VALUE,
            FONT_WEIGHT_TARGET_VALUE,
        ], "После снятия выделения начертание шрифта откатилось"
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор: массовое изменение элементов на слайде")
@allure.story("массовое изменение цвета заливки из быстрого меню")
def test_bulk_fill_color_applies_to_all_selected_shapes(
    browser: Browser, api_client, auth_token, ui_base_url
) -> None:
    """Критерий 1: цвет заливки из быстрого меню применяется ко всем фигурам."""
    presentation_id = _prepare_presentation(
        api_client,
        auth_token,
        [_shape(SHAPE_A_ID, 260, "ТЕКСТ ПЕРВОЙ"), _shape(SHAPE_B_ID, 620, "ТЕКСТ ВТОРОЙ")],
    )
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id, settle_ms=3_000)
        _select_shapes(page, [SHAPE_A_ID, SHAPE_B_ID])

        bubbles = _quick_menu_color_bubbles(page)
        expect(bubbles.first).to_be_visible(timeout=20_000)
        bubbles.first.click()
        _pick_palette_color(page, FILL_TARGET)

        items = _wait_for_items(
            api_client,
            auth_token,
            presentation_id,
            lambda rows: len(rows) == 2 and all(row.get("backgroundColor") == FILL_TARGET for row in rows),
            "Цвет заливки не применён ко всем выделенным фигурам",
        )
        assert [row.get("backgroundColor") for row in items] == [FILL_TARGET, FILL_TARGET]

        _deselect(page)
        rows = _items(api_client, auth_token, presentation_id)
        assert [row.get("backgroundColor") for row in rows] == [FILL_TARGET, FILL_TARGET], (
            "После снятия выделения цвет заливки откатился"
        )
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор: массовое изменение элементов на слайде")
@allure.story("массовое изменение цвета обводки из быстрого меню")
def test_bulk_border_color_applies_to_all_selected_shapes(
    browser: Browser, api_client, auth_token, ui_base_url
) -> None:
    """Критерий 1: цвет обводки из быстрого меню применяется ко всем фигурам."""
    presentation_id = _prepare_presentation(
        api_client,
        auth_token,
        [_shape(SHAPE_A_ID, 260, "ТЕКСТ ПЕРВОЙ"), _shape(SHAPE_B_ID, 620, "ТЕКСТ ВТОРОЙ")],
    )
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id, settle_ms=3_000)
        _select_shapes(page, [SHAPE_A_ID, SHAPE_B_ID])

        bubbles = _quick_menu_color_bubbles(page)
        expect(bubbles.nth(1)).to_be_visible(timeout=20_000)
        bubbles.nth(1).click()
        _pick_palette_color(page, BORDER_TARGET)

        items = _wait_for_items(
            api_client,
            auth_token,
            presentation_id,
            lambda rows: len(rows) == 2
            and all((row.get("stroke") or {}).get("color") == BORDER_TARGET for row in rows),
            "Цвет обводки не применён ко всем выделенным фигурам",
        )
        assert [(row.get("stroke") or {}).get("color") for row in items] == [BORDER_TARGET, BORDER_TARGET]

        _deselect(page)
        rows = _items(api_client, auth_token, presentation_id)
        assert [(row.get("stroke") or {}).get("color") for row in rows] == [BORDER_TARGET, BORDER_TARGET], (
            "После снятия выделения цвет обводки откатился"
        )
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор: массовое изменение элементов на слайде")
@allure.story("массовое изменение цвета текста из быстрого меню")
def test_bulk_text_color_applies_to_all_selected_shapes(
    browser: Browser, api_client, auth_token, ui_base_url
) -> None:
    """Критерий 1: цвет текста из быстрого меню применяется ко всем фигурам с текстом."""
    presentation_id = _prepare_presentation(
        api_client,
        auth_token,
        [_shape(SHAPE_A_ID, 260, "ТЕКСТ ПЕРВОЙ"), _shape(SHAPE_B_ID, 620, "ТЕКСТ ВТОРОЙ")],
    )
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id, settle_ms=3_000)
        _select_shapes(page, [SHAPE_A_ID, SHAPE_B_ID])

        bubbles = _quick_menu_color_bubbles(page)
        expect(bubbles.nth(2)).to_be_visible(timeout=20_000)
        bubbles.nth(2).click()
        _pick_palette_color(page, TEXT_TARGET)

        items = _wait_for_items(
            api_client,
            auth_token,
            presentation_id,
            lambda rows: len(rows) == 2 and all(row.get("color") == TEXT_TARGET for row in rows),
            "Цвет текста не применён ко всем выделенным фигурам",
        )
        assert [row.get("color") for row in items] == [TEXT_TARGET, TEXT_TARGET]

        _deselect(page)
        rows = _items(api_client, auth_token, presentation_id)
        assert [row.get("color") for row in rows] == [TEXT_TARGET, TEXT_TARGET], (
            "После снятия выделения цвет текста откатился"
        )
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор: массовое изменение элементов на слайде")
@allure.story("массовое изменение кегля из бокового меню")
def test_bulk_font_size_applies_to_all_selected_shapes(
    browser: Browser, api_client, auth_token, ui_base_url
) -> None:
    """Критерий 2: кегль из бокового меню применяется ко всем выделенным фигурам."""
    presentation_id = _prepare_presentation(
        api_client,
        auth_token,
        [_shape(SHAPE_A_ID, 260, "ТЕКСТ ПЕРВОЙ"), _shape(SHAPE_B_ID, 620, "ТЕКСТ ВТОРОЙ")],
    )
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id, settle_ms=3_000)
        _open_side_menu(page)
        _select_shapes(page, [SHAPE_A_ID, SHAPE_B_ID])

        side_menu = _side_menu(page)
        expect(side_menu.first).to_be_visible(timeout=30_000)
        size_input = side_menu.locator(FONT_SIZE_INPUT).first
        expect(size_input).to_be_visible(timeout=30_000)
        size_input.fill(str(FONT_SIZE_TARGET_PT))
        size_input.press("Enter")
        page.wait_for_timeout(2_000)

        items = _wait_for_items(
            api_client,
            auth_token,
            presentation_id,
            lambda rows: len(rows) == 2
            and all(row.get("fontSize") == FONT_SIZE_EXPECTED_PX for row in rows),
            "Кегль не применён ко всем выделенным фигурам",
        )
        assert [row.get("fontSize") for row in items] == [
            FONT_SIZE_EXPECTED_PX,
            FONT_SIZE_EXPECTED_PX,
        ]
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор: массовое изменение элементов на слайде")
@allure.story("меню для комбинации «фигура с текстом + фигура с текстом»")
def test_quick_menu_shows_text_tools_for_shapes_with_text(
    browser: Browser, api_client, auth_token, ui_base_url
) -> None:
    """Критерий 3: для фигур с текстом меню показывает инструменты работы с текстом."""
    presentation_id = _prepare_presentation(
        api_client,
        auth_token,
        [_shape(SHAPE_A_ID, 260, "ТЕКСТ ПЕРВОЙ"), _shape(SHAPE_B_ID, 620, "ТЕКСТ ВТОРОЙ")],
    )
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    try:
        page = context.new_page()
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id, settle_ms=3_000)
        _open_side_menu(page)
        _select_shapes(page, [SHAPE_A_ID, SHAPE_B_ID])

        bubbles = _quick_menu_color_bubbles(page)
        expect(bubbles.first).to_be_visible(timeout=20_000)
        with_text_bubbles = bubbles.count()
        assert with_text_bubbles >= 3, (
            "Для двух фигур с текстом быстрое меню должно содержать цвет заливки, "
            f"цвет обводки и цвет текста; найдено цветовых кнопок: {with_text_bubbles}"
        )

        side_menu = _side_menu(page)
        expect(side_menu.first).to_be_visible(timeout=30_000)
        assert side_menu.get_by_text("Шрифт", exact=True).count() >= 1, (
            "Для мультивыбора фигур с текстом боковое меню должно показывать шрифтовые правки"
        )
        assert side_menu.locator(FONT_SIZE_INPUT).count() >= 1, (
            "Для мультивыбора фигур с текстом боковое меню должно показывать поле кегля"
        )
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)
