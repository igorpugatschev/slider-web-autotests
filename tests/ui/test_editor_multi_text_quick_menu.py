"""Быстрое меню при мультивыборе текстовых объектов (задача 28804).

Oracle (карточка 28804 «WEB. Быстрое меню текст+текст»):
- при выделении 2 и более текстовых объектов быстрое меню обязано содержать
  (сверху вниз): Группировка, Выравнивание, Размер текста, Цвет текста,
  Начертания, Выравнивание текста, «...»;
- каждая функция применяется ко ВСЕМ выделенным текстовым объектам;
- если значения выделенных текстов разные, в меню показывается значение
  первого выделенного блока, изменение применяется ко всем;
- при 2+ выделенных текстах заголовок расширенного меню — «Текстовые блоки».

Независимый oracle построен из исходников кандидата `t_28804`
@ `65ebacb192786a1b2ce55815fec085670295d584`, а не из выводов пилота:

- новый `src/components/Items/types/TextTypes/MultiTextEditMenu.tsx` рендерится
  при `SelectHelperStore.allSelectedInGroupAreText()` (2+ элементов, все типа
  'text') и содержит: ToolWrapper `aria-label='Группировка'`, ToolWrapper
  `aria-label='Выравнивание объектов'`, InputNumber `aria-label='Set font size'`
  (min 1, max 512), ColorBubble `aria-label='Toggle color'`, TextStyleTool
  `aria-label='Text style'`, AlignTool `aria-label='Toggle text align'`;
- `applyToAll` прогоняет изменение по каждому выделенному item;
- значение поля размера = `Math.round(first.fontSize / 2.04)` — то есть
  значение ПЕРВОГО выделенного блока;
- `SideEditMenu.tsx`: заголовок расширенного меню —
  `allSelectedInGroupAreText() ? 'Текстовые блоки' : …`.

Регресс-маркер на базе (`6d8b87d445a5446339e476a910f84e979147f2c3`):
в мультивыборе нет пунктов `Группировка` и `Выравнивание объектов`, заголовок
расширенного меню — не «Текстовые блоки».
"""
from __future__ import annotations

import os

import allure
import pytest
from playwright.sync_api import Page, expect

from clients.api_client import APIClient
from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    duplicate_disposable_template,
    get_presentation_json,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.helpers.presentation_fixtures import _shape_item, _text_item
from tests.ui.helpers.editor_entry import login, open_presentation

pytestmark = [
    pytest.mark.ui,
    pytest.mark.stage_delta,
]

# Порядок пунктов быстрого меню по требованию карточки.
REQUIRED_MENU = [
    "Группировка",
    "Выравнивание объектов",
    "Set font size",
    "Toggle color",
    "Text style",
    "Toggle text align",
]
# Пункты, которые появляются только при мультивыборе.
MULTI_ONLY_MENU = ["Группировка", "Выравнивание объектов"]

PX_TO_PT = 2.04
FIRST_ID, SECOND_ID, CONTROL_ID = 4101, 4102, 4103
FIRST_PX, SECOND_PX, CONTROL_PX = 32, 48, 24
FIRST_TEXT = "Первый выбранный текст"
SECOND_TEXT = "Второй выбранный текст"
CONTROL_TEXT = "Невыбранный контроль"


def _doc(text: str, text_type: str = "main") -> dict:
    return {
        "type": "doc",
        "attrs": {"textType": text_type},
        "content": [
            {
                "type": "paragraph",
                "content": [{"type": "text", "text": text}],
            }
        ],
    }


def _text_block(item_id: int, left: int, top: int, font_size: int, text: str, text_type: str = "main") -> dict:
    item = _text_item(
        id=item_id,
        type="text",
        textType=text_type,
        top=top,
        left=left,
        width=600,
        height=100,
        fontSize=font_size,
    )
    item["value"] = _doc(text, text_type)
    return item


def _install_texts(api_client, auth_token: str, presentation_id: int, *, first_type: str = "main") -> None:
    """Положить в презентацию два выделяемых текста и один контрольный."""
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    slide = payload["slides"][0]
    slide["items"] = [
        _text_block(FIRST_ID, 200, 200, FIRST_PX, FIRST_TEXT, first_type),
        _text_block(SECOND_ID, 900, 400, SECOND_PX, SECOND_TEXT),
        _text_block(CONTROL_ID, 200, 700, CONTROL_PX, CONTROL_TEXT),
    ]
    slide["itemCount"] = len(slide["items"])
    set_presentation_json(api_client, auth_token, presentation_id, payload)


def _item(page: Page, item_id: int):
    return page.locator(f'#editorLayer #item_parent[data-id="{item_id}"][data-inboard="1"]')


def _toolbar(page: Page):
    return page.locator("[role=toolbar]:visible").last


def _toolbar_labels(page: Page) -> list[str]:
    return _toolbar(page).locator("[aria-label]").evaluate_all(
        "nodes => nodes.map(node => node.getAttribute('aria-label'))"
    )


def _select_two(page: Page) -> None:
    """Выделить два текста: клик по первому и Shift+клик по второму."""
    _item(page, FIRST_ID).click()
    page.wait_for_timeout(1_000)
    _item(page, SECOND_ID).click(modifiers=["Shift"])
    page.wait_for_timeout(1_500)


def _computed_font_size(page: Page, item_id: int) -> str:
    """Computed font-size текста внутри элемента (px)."""
    return page.evaluate(
        """(id) => {
            const root = document.querySelector(`#editorLayer #item_parent[data-id="${id}"]`);
            if (!root) return '';
            const leaves = [...root.querySelectorAll('*')].filter(
                el => (el.textContent || '').trim().length > 0 && el.children.length === 0,
            );
            return leaves.length ? getComputedStyle(leaves[0]).fontSize : '';
        }""",
        str(item_id),
    )


def _open_extended_menu(page: Page) -> None:
    """Открыть расширенное меню по кнопке «...» (последний элемент панели инструментов)."""
    dots = _toolbar(page).locator(":scope > div").last
    expect(dots).to_be_visible(timeout=20_000)
    dots.click()
    page.wait_for_timeout(2_000)


@allure.feature("Редактор")
@allure.story("быстрое меню при мультивыборе текстов содержит требуемые пункты")
def test_multi_text_quick_menu_contains_required_actions(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_texts(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)

        # одиночный выбор: групповых пунктов нет
        _item(page, FIRST_ID).click()
        page.wait_for_timeout(1_000)
        single_labels = _toolbar_labels(page)
        for label in MULTI_ONLY_MENU:
            assert label not in single_labels, (
                f"Пункт «{label}» не должен появляться при одиночном выборе: {single_labels}"
            )

        # мультивыбор: требуемые пункты присутствуют в заданном порядке
        _select_two(page)
        labels = _toolbar_labels(page)
        ordered = [label for label in labels if label in REQUIRED_MENU]
        assert ordered == REQUIRED_MENU, f"Нарушен состав/порядок быстрого меню: {labels}"
        for label in REQUIRED_MENU:
            expect(page.get_by_role("menuitem", name=label, exact=True)).to_be_visible()
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("изменение размера применяется ко всем выделенным текстам")
def test_font_size_applies_to_all_selected_texts(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_texts(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _select_two(page)

        size_input = page.locator("[aria-label='Set font size'] input").first
        expect(size_input).to_be_visible(timeout=20_000)

        # в меню показывается значение ПЕРВОГО выделенного блока (32 px -> 16 pt),
        # хотя у второго блока другое значение (48 px -> 24 pt)
        assert size_input.input_value() == str(round(FIRST_PX / PX_TO_PT)), (
            f"Ожидалось значение первого блока {round(FIRST_PX / PX_TO_PT)}, "
            f"получено {size_input.input_value()}"
        )

        new_pt = 40
        size_input.click()
        size_input.fill(str(new_pt))
        size_input.press("Enter")
        page.wait_for_timeout(2_000)

        expected_px = f"{round(new_pt * PX_TO_PT)}px"
        assert _computed_font_size(page, FIRST_ID) == expected_px, (
            f"Размер первого текста не применён: {_computed_font_size(page, FIRST_ID)}"
        )
        assert _computed_font_size(page, SECOND_ID) == expected_px, (
            f"Размер второго текста не применён: {_computed_font_size(page, SECOND_ID)}"
        )
        assert _computed_font_size(page, CONTROL_ID) == f"{CONTROL_PX}px", (
            "Размер изменился у текста, который не был выделен"
        )
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("заголовок расширенного меню при 2+ текстах — «Текстовые блоки»")
def test_extended_menu_title_for_multi_text_selection(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_texts(api_client, auth_token, presentation_id, first_type="title")
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _select_two(page)

        _open_extended_menu(page)

        expect(page.get_by_text("Текстовые блоки", exact=True)).to_have_count(1)
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("группировка объединяет все выделенные тексты")
def test_grouping_merges_selected_texts(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_texts(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _select_two(page)

        page.get_by_role("menuitem", name="Группировка", exact=True).click()
        page.wait_for_timeout(2_000)

        group = page.locator('#editorLayer #item_parent[data-type="msoGroup"]')
        expect(group).to_have_count(1, timeout=20_000)
        for item_id in (FIRST_ID, SECOND_ID):
            expect(group.locator(f'#item_parent[data-id="{item_id}"]')).to_have_count(1)
        # невыделенный текст в группу не попал
        assert page.locator('#editorLayer #item_parent[data-type="msoGroup"] #item_parent[data-id="4103"]').count() == 0
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


# --- Расширение покрытия по требованиям Вики (сценарии массового выделения) ---

SHAPE_ID = 4200
TEXT_ONLY_MENU = ["Set font size", "Toggle color", "Text style", "Toggle text align", "Toggle bullet list"]
FIVE_IDS = [4301, 4302, 4303, 4304, 4305]


def _select_many(page: Page, ids: list[int]) -> None:
    """Выделить несколько объектов: клик по первому и Shift+клики по остальным."""
    _item(page, ids[0]).click()
    page.wait_for_timeout(1_000)
    for item_id in ids[1:]:
        _item(page, item_id).click(modifiers=["Shift"])
        page.wait_for_timeout(600)
    page.wait_for_timeout(1_500)


def _install_mixed_items(api_client, auth_token: str, presentation_id: int) -> None:
    """Два текста и фигура на одном слайде."""
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    slide = payload["slides"][0]
    shape = _shape_item(
        id=SHAPE_ID,
        slideId=slide.get("id", 1),
        top=520,
        left=800,
        width=240,
        height=180,
    )
    first = _text_block(FIRST_ID, 200, 200, FIRST_PX, FIRST_TEXT)
    first["customLayerName"] = "QA TEXT ONE"
    second = _text_block(SECOND_ID, 200, 450, SECOND_PX, SECOND_TEXT)
    second["customLayerName"] = "QA TEXT TWO"
    shape["customLayerName"] = "QA SHAPE"
    slide["items"] = [first, second, shape]
    slide["itemCount"] = len(slide["items"])
    set_presentation_json(api_client, auth_token, presentation_id, payload)


def _install_five_texts(api_client, auth_token: str, presentation_id: int) -> None:
    """Пять текстовых блоков разного размера."""
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    slide = payload["slides"][0]
    positions = [(100, 100), (100, 250), (100, 400), (100, 550), (100, 700)]
    slide["items"] = [
        _text_block(item_id, left, top, 20 + index * 4, f"Текст {index + 1}")
        for index, (item_id, (left, top)) in enumerate(zip(FIVE_IDS, positions, strict=True))
    ]
    slide["itemCount"] = len(slide["items"])
    set_presentation_json(api_client, auth_token, presentation_id, payload)


def _open_layers_panel(page: Page) -> None:
    """Открыть панель слоёв через меню текущего выделения."""
    layer_menu = page.get_by_role("menuitem", name="Layer menu")
    expect(layer_menu).to_have_count(1)
    layer_menu.click(trial=True)
    layer_menu.click()
    show_layers = page.get_by_role("option", name="Показать слои")
    expect(show_layers).to_have_count(1)
    show_layers.click(trial=True)
    show_layers.click()
    expect(page.get_by_text("Слои", exact=True)).to_be_visible()


def _layer_row(page: Page, custom_name: str):
    """Строка панели слоёв по пользовательскому имени объекта."""
    title = page.locator(f'span[title="{custom_name}"]')
    expect(title).to_have_count(1)
    row = title.locator("..")
    expect(row).to_be_visible()
    return row


def _menuitem(page: Page, label: str):
    return page.get_by_role("menuitem", name=label, exact=True)


@allure.feature("Редактор")
@allure.story("смешанный выбор (текст + фигура) оставляет только общие действия")
def test_mixed_selection_shows_only_common_actions(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_mixed_items(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)

        # Смешанный выбор (текст + фигура) на холсте не собирается: Shift-клик по фигуре
        # снимает выделение текста. Штатный путь — панель слоёв.
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        _item(page, SECOND_ID).click()
        page.wait_for_timeout(1_200)
        _open_layers_panel(page)
        _layer_row(page, "QA TEXT ONE").click()
        page.wait_for_timeout(900)
        _layer_row(page, "QA SHAPE").click(modifiers=["Shift"])
        page.wait_for_timeout(1_500)

        # Для смешанного набора рендерится общее меню GroupItemMenu: только иконки без
        # подписей — выравнивание, цвет и «...». Текстовых действий в нём нет.
        toolbar = page.locator("[role=toolbar][class*='edit_container']").first
        expect(toolbar).to_be_visible(timeout=20_000)
        labels = _toolbar_labels(page)
        for label in TEXT_ONLY_MENU:
            assert label not in labels, (
                f"Текстовое действие «{label}» не должно показываться при выборе текста с фигурой: {labels}"
            )
        options = toolbar.locator("[class*='option-']")
        assert 1 <= options.count() <= 4, (
            f"У смешанного выделения ожидался компактный набор общих действий, "
            f"фактически {options.count()}: {labels}"
        )
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("изменение размера применяется ко всем пяти выделенным текстам")
def test_font_size_applies_to_five_selected_texts(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_five_texts(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _select_many(page, FIVE_IDS)

        size_input = page.locator("[aria-label='Set font size'] input").first
        expect(size_input).to_be_visible(timeout=20_000)
        size_input.click()
        size_input.fill("30")
        size_input.press("Enter")
        page.wait_for_timeout(2_000)

        expected_px = f"{round(30 * PX_TO_PT)}px"
        for index, item_id in enumerate(FIVE_IDS):
            actual = _computed_font_size(page, item_id)
            assert actual == expected_px, (
                f"Размер не применён к тексту #{index + 1} (id={item_id}): {actual} != {expected_px}"
            )
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("начертания и выравнивание текста применяются ко всем выделенным")
def test_text_style_and_align_apply_to_all_selected(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_texts(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _select_two(page)

        _menuitem(page, "Text style").click()
        page.wait_for_timeout(1_000)
        bold = page.get_by_role("menuitemcheckbox", name="Жирный", exact=True)
        expect(bold).to_be_visible(timeout=20_000)
        bold.click()
        page.wait_for_timeout(1_500)
        assert bold.get_attribute("aria-checked") == "true", "Начертание «Жирный» не применилось к выделению"

        page.keyboard.press("Escape")
        _select_two(page)
        _menuitem(page, "Toggle text align").click()
        right = page.get_by_role("menuitemradio", name="По правому краю", exact=True)
        expect(right).to_be_visible(timeout=20_000)
        right.click()
        page.wait_for_timeout(1_500)

        _menuitem(page, "Toggle text align").click()
        expect(page.get_by_role("menuitemradio", name="По правому краю", exact=True)).to_have_attribute(
            "aria-checked", "true", timeout=20_000
        )

        page.keyboard.press("Escape")
        _select_two(page)
        _menuitem(page, "Toggle color").click()
        page.locator('[class*="add_color_buttons"] button:visible').first.click()
        page.locator('[class*="input_hex"] input:visible').fill("D12F45")
        page.get_by_role("button", name="Выбрать", exact=True).click()

        def selected_colors_saved(document):
            return {
                item["id"] for item in document["slides"][0]["items"]
                if item.get("color", "").lower() == "#d12f45"
            } == {FIRST_ID, SECOND_ID}

        saved = wait_for_presentation_json(
            page, api_client, auth_token, presentation_id, selected_colors_saved,
            description="Новый цвет сохранён ровно у двух выбранных текстов",
        )
        items = {item["id"]: item for item in saved["slides"][0]["items"]}
        for item_id in (FIRST_ID, SECOND_ID):
            assert str(items[item_id]["fontWeight"]) == "700"
            assert items[item_id]["textAlign"] == "right"
        control = items[CONTROL_ID]
        assert control["color"] == "text"
        assert str(control["fontWeight"]) == "400"
        assert control["textAlign"] == "left"
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("выравнивание объектов меняет координаты всех выделенных текстов")
def test_object_alignment_changes_all_selected_coordinates(browser, ui_base_url, api_client, auth_token):
    presentation_id = create_disposable_presentation(api_client, auth_token)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _install_texts(api_client, auth_token, presentation_id)
        login(page, ui_base_url)
        open_presentation(page, ui_base_url, presentation_id)
        _select_two(page)

        _menuitem(page, "Выравнивание объектов").click()
        align_left = page.locator("[title='Выровнять по левому краю']").first
        expect(align_left).to_be_visible(timeout=20_000)
        align_left.click()
        page.wait_for_timeout(2_000)

        first_box = _item(page, FIRST_ID).bounding_box()
        second_box = _item(page, SECOND_ID).bounding_box()
        assert first_box and second_box, "Не удалось измерить положение выделенных текстов"
        assert abs(first_box["x"] - second_box["x"]) <= 2, (
            f"Выравнивание по левому краю не применилось ко всем: {first_box['x']} != {second_box['x']}"
        )
    finally:
        context.close()
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)


def _content_credentials() -> tuple[APIClient, str]:
    """Клиент и токен аккаунта, которому принадлежат QA-шаблоны."""
    client = APIClient(base_url=os.environ["BASE_URL"].rstrip("/"))
    response = client.post(
        "/api/v1/auth/login",
        json={"email": os.environ["QA_CONTENT_EMAIL"], "password": os.environ["QA_CONTENT_PASSWORD"]},
    )
    return client, response.json()["data"]["access_token"]


@allure.feature("Редактор")
@allure.story("в режиме шаблона мультивыбор текстов даёт смарт-объект")
def test_template_mode_multi_text_has_smart_object_action(browser, ui_base_url, api_client, auth_token):
    source_template_id = int(os.environ["QA_CONTENT_TEMPLATE_ID"])
    content_client, content_token = _content_credentials()
    template_id = duplicate_disposable_template(content_client, content_token, source_template_id)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        payload = get_presentation_json(content_client, content_token, template_id)
        text_ids = [
            item["id"]
            for slide in payload["slides"]
            for item in slide.get("items", [])
            if item.get("type") == "text"
        ][:2]
        assert len(text_ids) == 2, f"В шаблоне меньше двух текстовых блоков: {text_ids}"

        login(page, ui_base_url)
        page.goto(
            f"{ui_base_url}/dashboard/edit_web_template?presentation_id={template_id}",
            wait_until="domcontentloaded",
            timeout=90_000,
        )
        expect(page.locator("#editorLayer")).to_be_visible(timeout=60_000)
        page.wait_for_timeout(4_000)

        _select_many(page, text_ids)
        labels = _toolbar_labels(page)
        assert "Создать Смарт-объект" in labels, (
            f"В режиме шаблона при мультивыборе текстов нет действия смарт-объекта: {labels}"
        )
    finally:
        context.close()
        delete_presentation(content_client, content_token, template_id, raise_on_failure=False)
