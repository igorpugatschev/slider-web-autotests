"""Цвет, заголовки выделения и неизменность остальных действий: AC1–AC15."""

import base64
import os

import allure
import pytest
from PIL import Image
from playwright.sync_api import expect

from models.dashboard import DashboardPresentationsResponse
from tests.ui import conftest as ui_fixtures
from tests.ui.editor_content_helpers import (
    delete_presentation,
    upload_local_image,
    wait_for_presentation_json,
)
from tests.ui.editor_tables_helpers import open_table_picker, select_table_size
from tests.ui.test_editor_chart_style_settings import (
    _create_presentation_from_template,
    _fork_to_own_presentation,
)
from tests.ui.test_editor_slide_lifecycle_regression import _open_additional_slide_menu
from tests.ui.test_editor_text_blocks import _create_text_block, _text_editor, _text_object

pytestmark = [
    pytest.mark.ui,
    pytest.mark.concurrent_safe("owned"),
    allure.story("Меню множественного выделения"),
]


@pytest.fixture
def auth_storage_state(browser, browser_name, tmp_path_factory, primary_ui_role):
    """Повторный штатный UI-вход перед тестом вместо истёкшей legacy-сессии."""
    yield from ui_fixtures.auth_storage_state.__wrapped__(
        browser, browser_name, tmp_path_factory, primary_ui_role,
    )


def _presentation_has_item(payload, item_id):
    return any(
        str(item.get("id")) == str(item_id)
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
    )


def _wait_for_background_image(page):
    page.wait_for_function(
        """async () => {
            const board=document.querySelector('#editorLayer #board[data-cur-board="current"]');
            if (!board) return false;
            const css=getComputedStyle(board).backgroundImage;
            if (!css.startsWith('url(')) return false;
            const im=new Image(); im.src=css.slice(4,-1).replace(/^"|"$/g,'');
            try { await im.decode(); } catch { return false; }
            return im.naturalWidth===113 && im.naturalHeight===71;
        }""",
        timeout=45_000,
    )


@pytest.fixture
def owned_editor(authed_page, ui_base_url, api_client, auth_token, qa_owned_resources):
    """Пустой UI-созданный документ, принадлежащий аккаунту текущего browser-процесса."""
    page = authed_page
    template_url = _create_presentation_from_template(page, ui_base_url)
    text_id = _create_text_block(page, "Основной текст", "main")
    page.keyboard.type(qa_owned_resources.namespace)
    presentation_id = _fork_to_own_presentation(page, template_url)

    response = api_client.get(
        "/api/v1/dashboard/presentation",
        headers={"Authorization": f"Bearer {auth_token}"},
        params={"page": 1, "limit": 12, "title": "my"},
    )
    response.raise_for_status()
    owned = DashboardPresentationsResponse.model_validate(response.json())
    assert any(item.id == presentation_id for item in owned.data or []), (
        "Fork не подтверждён среди презентаций текущего тестового аккаунта"
    )
    qa_owned_resources.created("presentation", presentation_id)

    try:
        wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload: _presentation_has_item(payload, text_id),
            description="временный маркер владения сохранён",
        )
        page.keyboard.press("Escape")
        marker = _text_object(page, text_id)
        # Клик по тексту возвращает режим ввода. Выделяем объект с канвы.
        page.locator('#editorLayer [data-cur-board="current"]').click(position={"x": 5, "y": 5})
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.press("Delete")
        expect(marker).to_have_count(0)
        expect(page.locator('#editorLayer #item_parent[data-inboard="1"]')).to_have_count(0)
        wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload: not _presentation_has_item(payload, text_id),
            description="временный маркер владения удалён",
        )
        yield page, page.url, presentation_id
    finally:
        qa_owned_resources.require_owned("presentation", presentation_id)
        delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner=qa_owned_resources.namespace,
        )


@pytest.mark.parametrize("kinds", [
    ("shape", "shape"),
    ("image", "image"),
    ("shape", "image"),
    ("image", "text"),
    ("shape", "image", "text"),
    ("text",),
    ("text", "text"),
    ("image",),
    ("chart",),
    ("shape", "chart"),
    ("chart", "chart"),
    ("image", "chart"),
    ("text", "chart"),
    ("text", "shape"),
    ("table", "shape"),
    ("table", "image"),
    ("table", "text"),
    ("table", "chart"),
    ("table", "table"),
    ("table",),
    ("model3d",),
    ("model3d", "shape"),
    ("model3d", "image"),
    ("model3d", "text"),
    ("model3d", "chart"),
    ("model3d", "table"),
    ("model3d", "model3d"),
])
def test_selection_color_and_titles(owned_editor, browser, tmp_path, kinds):
    """Цвет выделения, заголовки, переходы и регресс прежних действий меню."""
    page, saved_url, _ = owned_editor
    if "model3d" in kinds:
        page.set_viewport_size({"width": 1920, "height": 1080})
    print("BROWSER_RESULT", browser.version, page.evaluate("navigator.userAgent"))
    items = page.locator('#editorLayer #item_parent[data-inboard="1"]')
    colors = page.locator('#editorLayer #editContent[style*="background"]')
    side_menu = page.locator(".dropdown-side-menu")
    box = page.locator("#colWrapperBoard").bounding_box()
    assert box, "Канва должна иметь видимые границы"
    image = tmp_path / "selection.png"
    image.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAGAAAABgCAIAAABt+uBvAAAApElEQVR4nO3QQQ0AIBDAsNOCWsQhCgd82aPJBCydtY8ezfeDeIAAAQIEKBwgQIAAAQoHCBAgQIDCAQIECBCgcIAAAQIEKBwgQIAAAQoHCBAgQIDCAQIECBCgcIAAAQIEKBwgQIAAAQoHCBAgQIDCAQIECBCgcIAAAQIEKBwgQIAAAQoHCBAgQIDCAQIECBCgcIAAAQIEKBwgQIAAAQoHCBAgQD+7CaSbDfsGB8AAAAAASUVORK5CYII="
    ))
    for index, kind in enumerate(kinds):
        if kind == "image":
            page.get_by_text("Медиа", exact=True).first.click()
            upload_local_image(page, image)
        elif kind == "text":
            page.get_by_role("button", name="Open text popup", exact=True).click()
            page.get_by_text("Основной текст", exact=True).first.click()
            page.keyboard.type("Проверка выделения")
        elif kind == "chart":
            page.get_by_text("Диаграммы", exact=True).first.click()
            page.get_by_test_id("chart-button").first.click()
        elif kind == "model3d":
            page.get_by_text("3D модели", exact=True).first.click()
            search = page.get_by_placeholder("Искать на sketchfab")
            key_input = page.get_by_placeholder("Введите полученный ключ...")
            expect(search.or_(key_input)).to_be_visible(timeout=30_000)
            if key_input.is_visible():
                token = os.environ.get("SKETCHFAB_API_TOKEN")
                assert token, "Настройте SKETCHFAB_API_TOKEN в окружении запуска"
                key_input.fill(token)
                key_input.locator("..").locator("span").click()
            expect(search).to_be_visible(timeout=30_000)
            search.fill("cube")
            # Имя превью не уникально; после обновления поиска выбираем карточку.
            expect(page.get_by_role("link", name="JojoInMess", exact=True)).to_be_visible(timeout=30_000)
            card = page.get_by_role("link", name="JojoInMess", exact=True).locator("..").locator("..")
            card.get_by_role("img", name="123", exact=True).hover()
            card.get_by_role("button", name="Вставить через Slider", exact=True).click()
            expect(page.locator('#editorLayer #item_parent[data-inboard="1"][data-type="model3d"]')).to_have_count(
                kinds[:index + 1].count("model3d"), timeout=120_000
            )
        elif kind == "table":
            open_table_picker(page)
            select_table_size(page, rows=2, columns=2)
            expect(page.locator('#editorLayer [class*="table_container"]')).to_have_count(
                kinds[:index + 1].count("table")
            )
        else:
            page.get_by_text("Фигуры", exact=True).first.click()
            # У вариантов фигур нет role/name: fallback к сетке вариантов.
            page.locator('[class*="dropdowng_grid__item"]').first.click()
            page.mouse.click(
                box["x"] + box["width"] * (0.25 + index * 0.3),
                box["y"] + box["height"] * 0.3,
            )
        expect(items).to_have_count(index + 1, timeout=30_000)
        if index == 0 and kind == "shape":
            expect(colors.first).to_be_visible()
            colors.first.click()
            expect(page.get_by_role("button", name="Select color accent1", exact=True)).to_be_visible()
            page.keyboard.press("Escape")
        elif index == 0 and kind == "image":
            expect(colors).to_have_count(0)
    # Escape завершает редактирование текста; Select all выделяет объекты.
    page.keyboard.press("Escape")
    # Снять текстовый фокус кликом по свободному месту, а не по перекрытому объекту.
    page.mouse.click(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.9)
    page.keyboard.press("ControlOrMeta+a")
    expect(items).to_have_count(len(kinds))
    toolbar = page.locator("[role=toolbar]:visible").last
    expect(toolbar).to_be_visible()
    all_shapes = all(kind == "shape" for kind in kinds)
    text_only = all(kind == "text" for kind in kinds)
    if all_shapes:
        # AC9: структурные fallback-контролы подтверждены фактическим DOM.
        toolbar.get_by_role("button", name="Increment value", exact=True).click()
        page.mouse.click(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.9)
        page.keyboard.press("ControlOrMeta+a")
        expect(toolbar.get_by_role("spinbutton")).to_have_value("1")
        for item in items.all():
            expect(item.locator("svg path").first).to_have_css("stroke-width", "1px")
        previous_strokes = items.evaluate_all(
            "nodes => nodes.map(n => getComputedStyle(n.querySelector('svg path')).stroke)"
        )
        colors.nth(1).click()
        page.get_by_role("button", name="Select color accent3", exact=True).click()
        for item, previous in zip(items.all(), previous_strokes, strict=True):
            expect(item.locator("svg path").first).not_to_have_css("stroke", previous)
        page.keyboard.press("Escape")
        toolbar.get_by_role("button", name="Группировка", exact=True).click()
        group = page.locator('#editorLayer #item_parent[data-type="msoGroup"]')
        expect(group).to_have_count(1)
        expect(group.locator('#item_parent[data-type="shape"]')).to_have_count(2)
        page.keyboard.press("ControlOrMeta+z")
        expect(group).to_have_count(0)
        page.keyboard.press("ControlOrMeta+a")
        toolbar.locator(":scope > div").nth(3).locator(":scope > #editContent").click()
        page.locator('[title="Выровнять по левому краю"]').first.click()
        shape_boxes = [item.bounding_box() for item in items.all()]
        assert all(shape_boxes)
        assert abs(shape_boxes[0]["x"] - shape_boxes[1]["x"]) <= 2
        # Меню открывается только в одну сторону; повторный клик и Escape
        # не являются контрактом закрытия. Проверяем штатный внешний клик.
        page.mouse.click(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.9)
        expect(page.locator('[title="Выровнять по левому краю"]').first).not_to_be_visible()
        page.keyboard.press("ControlOrMeta+z")
        page.mouse.click(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.9)
        page.keyboard.press("ControlOrMeta+a")
        expect(colors.first).to_be_visible()
        previous_fills = items.evaluate_all(
            "nodes => nodes.map(n => getComputedStyle(n.querySelector('svg stop')).stopColor)"
        )
        colors.first.click()
        page.get_by_role("button", name="Select color accent2", exact=True).click()
        for item, previous in zip(items.all(), previous_fills, strict=True):
            expect(item.locator("svg stop").first).not_to_have_css("stop-color", previous)
        page.keyboard.press("Escape")
        toolbar.locator(":scope > div").nth(4).locator(":scope > #editContent").click()
        page.get_by_text("Объединение", exact=True).click()
        expect(items).to_have_count(1)
        page.keyboard.press("ControlOrMeta+z")
        expect(items).to_have_count(2)
        # После Undo вернуть клавиатурный фокус канве штатным кликом.
        page.mouse.click(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.9)
        page.keyboard.press("ControlOrMeta+a")
        expect(toolbar).to_be_visible()
    elif kinds == ("table",):
        # Табличные контролы нельзя считать универсальным цветом объекта
        # по одному общему CSS-селектору. Здесь проверяется AC14 — заголовок.
        expect(items.locator('[class*="table_container"]')).to_have_count(1)
    elif not text_only:
        expect(colors).to_have_count(0)
        expect(page.get_by_role("menuitem", name="Toggle color", exact=True)).to_have_count(0)
    else:
        # AC9: штатный цвет текста не является общим контролом цвета объектов.
        expect(page.get_by_role("menuitem", name="Toggle color", exact=True)).to_be_visible()
        size = page.locator('[aria-label="Set font size"] input').first
        previous_sizes = items.locator("#content").evaluate_all(
            "nodes => nodes.map(n => getComputedStyle(n).fontSize)"
        )
        size.fill("20")
        size.press("Enter")
        expect(size).to_have_value("20")
        size.press("Tab")
        expect(size).not_to_be_focused()
        page.keyboard.press("Shift+Tab")
        expect(size).to_be_focused()
        for content, previous in zip(items.locator("#content").all(), previous_sizes, strict=True):
            expect(content).not_to_have_css("font-size", previous)
        if len(kinds) > 1:
            previous_colors = items.locator("#content").evaluate_all(
                "nodes => nodes.map(n => getComputedStyle(n.querySelector('span') || n).color)"
            )
            page.get_by_role("menuitem", name="Toggle color", exact=True).click()
            page.get_by_role("radio", name="Select color accent2", exact=True).click()
            for content, previous in zip(items.locator("#content").all(), previous_colors, strict=True):
                expect(content.locator("span").first).not_to_have_css("color", previous)
            page.keyboard.press("Escape")
            page.get_by_role("menuitem", name="Text style", exact=True).click()
            bold = page.get_by_role("menuitemcheckbox", name="Жирный", exact=True)
            bold.click()
            expect(bold).to_have_attribute("aria-checked", "true")
            for content in items.locator("#content").all():
                expect(content.locator("strong")).to_contain_text("Проверка выделения")
            page.keyboard.press("Escape")
            page.get_by_role("menuitem", name="Toggle text align", exact=True).click()
            page.get_by_role("menuitemradio", name="По правому краю", exact=True).click()
            for content in items.locator("#content").all():
                expect(content).to_have_css("text-align", "right")
            page.get_by_role("menuitem", name="Выравнивание объектов", exact=True).click()
            page.locator('[title="Выровнять по левому краю"]').first.click()
            first_box, second_box = items.nth(0).bounding_box(), items.nth(1).bounding_box()
            assert first_box and second_box
            assert abs(first_box["x"] - second_box["x"]) <= 2
            page.keyboard.press("Escape")
            toolbar.get_by_role("button", name="Группировка", exact=True).click()
            group = page.locator('#editorLayer #item_parent[data-type="msoGroup"]')
            expect(group).to_have_count(1)
            expect(group.locator('#item_parent[data-type="text"]')).to_have_count(len(kinds))
            page.keyboard.press("ControlOrMeta+z")
            expect(group).to_have_count(0)
            page.keyboard.press("ControlOrMeta+a")
    # Структурная кнопка «...»: у этого контрола пока нет доступного имени.
    if not side_menu.is_visible():
        toolbar.locator(":scope > div").last.click()
    if kinds == ("table", "chart"):
        print("TABLE_CHART_SELECTION", items.evaluate_all(
            """nodes => nodes.map(n => ({
                type:n.dataset.type,
                tables:n.querySelectorAll('[class*="table_container"]').length,
                cells:n.querySelectorAll('[data-cell]').length
            }))"""
        ), side_menu.locator("[title]").evaluate_all("nodes => nodes.map(n => n.title)"),
            toolbar.aria_snapshot())
    expected_title = (
        "Текстовый блок" if kinds == ("text",) else
        "Текстовые блоки" if text_only else
        "Изображение" if kinds == ("image",) else
        "Диаграмма" if kinds == ("chart",) else
        "Таблица" if kinds == ("table",) else
        "3D объект" if kinds == ("model3d",) else
        "Фигуры" if all_shapes else
        "Выделение элементов" if len(set(kinds)) == 1 else "Смешанные элементы"
    )
    expect(side_menu.locator(f'[title="{expected_title}"]')).to_be_visible()
    print("COLOR_SELECTION_RESULT", kinds, page.url)
    if kinds == ("shape", "shape"):
        page.keyboard.press("Escape")
        page.get_by_text("Медиа", exact=True).first.click()
        upload_local_image(page, image)
        expect(items).to_have_count(3, timeout=30_000)
        page.keyboard.press("ControlOrMeta+a")
        expect(colors).to_have_count(0)
        # Undo удаляет добавленный объект; повторная загрузка возвращает смешанное выделение.
        page.keyboard.press("ControlOrMeta+z")
        expect(items).to_have_count(2)
        page.keyboard.press("ControlOrMeta+a")
        expect(colors.first).to_be_visible()
        page.get_by_text("Медиа", exact=True).first.click()
        upload_local_image(page, image)
        expect(items).to_have_count(3, timeout=30_000)
        page.keyboard.press("ControlOrMeta+a")
        expect(colors).to_have_count(0)
        page.locator("[role=toolbar]:visible").last.locator(":scope > div").last.click()
        expect(side_menu.locator('[title="Смешанные элементы"]')).to_be_visible()
        # Фон открывается явной командой, а не предположением о сохранении панели.
        board = page.locator('#editorLayer [data-cur-board="current"]')
        bounds = board.bounding_box()
        assert bounds
        board.click(button="right", position={
            "x": bounds["width"] * 0.9, "y": bounds["height"] * 0.9,
        })
        page.get_by_text("Редактировать слайд", exact=True).first.click()
        expect(side_menu.locator('[title="Фон слайда"]')).to_be_visible()
        # Выделение изменяется без удаления объектов: Shift добавляет/исключает изображение.
        items.nth(0).click()
        items.nth(1).click(modifiers=["Shift"])
        expect(colors.first).to_be_visible()
        items.nth(2).click(modifiers=["Shift"])
        expect(colors).to_have_count(0)
        items.nth(2).click(modifiers=["Shift"])
        expect(colors.first).to_be_visible()
        expect(side_menu.locator('[title="Фигуры"]')).to_be_visible()
        board.click(button="right", position={
            "x": bounds["width"] * 0.9, "y": bounds["height"] * 0.9,
        })
        page.get_by_text("Редактировать слайд", exact=True).first.click()
        items.nth(1).click()
        expect(colors.first).to_be_visible()
        expect(side_menu.locator('[title="Фигура"]')).to_be_visible()
        board.click(button="right", position={
            "x": bounds["width"] * 0.9, "y": bounds["height"] * 0.9,
        })
        page.get_by_text("Редактировать слайд", exact=True).first.click()
        expect(side_menu.locator('[title="Фон слайда"]')).to_be_visible()
        saved_url = page.url
        back = page.get_by_role("button").first
        back.hover()
        expect(page.get_by_text("Назад", exact=True)).to_be_visible()
        back.click()
        page.wait_for_url("**/dashboard/presentations**")
        page.goto(saved_url, wait_until="domcontentloaded")
        expect(items).to_have_count(3, timeout=30_000)
        page.keyboard.press("ControlOrMeta+a")
        expect(page.locator("[role=toolbar]:visible")).to_be_visible()
        expect(colors).to_have_count(0)
        print("PERSISTENCE_RESULT", saved_url)


def test_slide_background_entry_and_editing(owned_editor, tmp_path):
    """AC13/15: пустой слайд, закрытие/повторное открытие, правка и сохранение фона."""
    page, saved_url, _ = owned_editor
    page.set_viewport_size({"width": 1920, "height": 1080})
    board = page.locator('#editorLayer #board[data-cur-board="current"]')
    expect(board).to_be_visible()
    bounds = board.bounding_box()
    assert bounds
    viewport = page.viewport_size
    assert viewport
    x = (max(bounds["x"], 0) + min(bounds["x"] + bounds["width"], viewport["width"])) / 2
    y = (max(bounds["y"], 0) + min(bounds["y"] + bounds["height"], viewport["height"])) / 2
    page.wait_for_function(
        "([x,y]) => Boolean(document.elementFromPoint(x,y)?.closest('#colWrapperBoard'))",
        arg=[x, y], timeout=10_000
    )
    page.mouse.click(x, y, button="right")
    page.get_by_text("Редактировать слайд", exact=True).first.click()
    panel = page.locator(".dropdown-side-menu")
    header = panel.locator('[title="Фон слайда"]')
    expect(header).to_be_visible()
    header.get_by_role("button").click()
    expect(panel).not_to_be_visible()
    page.mouse.click(x, y, button="right")
    page.get_by_text("Редактировать слайд", exact=True).first.click()
    expect(header).to_be_visible()
    assert page.url == saved_url, "Открытие/закрытие меню не должно изменять документ"
    original = board.evaluate("node => getComputedStyle(node).backgroundColor")
    hex_input = panel.get_by_role("textbox")
    hex_input.fill("123456")
    hex_input.press("Enter")
    expect(board).to_have_css("background-color", "rgb(18, 52, 86)")
    page.keyboard.press("ControlOrMeta+z")
    expect(board).to_have_css("background-color", original)
    page.keyboard.press("ControlOrMeta+Shift+z")
    expect(board).to_have_css("background-color", "rgb(18, 52, 86)")
    panel.get_by_role("button", name="Градиент", exact=True).click()
    expect(panel.get_by_role("button", name="Градиент", exact=True)).to_have_attribute("aria-pressed", "true")
    page.wait_for_function(
        """() => getComputedStyle(document.querySelector('#editorLayer #board[data-cur-board="current"]'))
            .backgroundImage.includes('gradient')"""
    )
    panel.get_by_role("button", name="Цвет", exact=True).click()
    expect(board).to_have_css("background-color", "rgb(18, 52, 86)")
    photo = tmp_path / "selection-background.png"
    Image.new("RGB", (113, 71), "#138751").save(photo)
    replace = page.get_by_text("Заменить фото", exact=True).filter(visible=True)
    if not replace.is_visible():
        _open_additional_slide_menu(page)
    replace.click()
    page.get_by_text("Загрузить", exact=True).filter(visible=True).click()
    page.locator('input[name="media_img"]').set_input_files(photo)
    _wait_for_background_image(page)
    saved_url = page.url
    # У кнопки «Назад» нет accessible name; backButtonBox в runtime не найден.
    # Скриншот и порядок HeaderEditor подтверждают первую кнопку слева в шапке.
    back_button = page.get_by_role("button").first
    back_bounds = back_button.bounding_box()
    assert back_bounds and back_bounds["x"] < 80 and back_bounds["y"] < 80
    back_button.click()
    page.wait_for_url("**/dashboard/presentations**", timeout=60_000, wait_until="domcontentloaded")
    page.goto(saved_url, wait_until="domcontentloaded")
    _wait_for_background_image(page)
    print("BACKGROUND_PERSISTENCE_RESULT", saved_url)


@pytest.mark.parametrize("operation", [
    "Вычитание", "Пересечение", "Исключение", "Разделение",
])
def test_remaining_boolean_actions_keep_history(owned_editor, operation):
    """AC9: остальные булевы команды работают на UI-фигурах и отменяются без потерь."""
    page, _, _ = owned_editor
    box = page.locator("#colWrapperBoard").bounding_box()
    assert box
    items = page.locator('#editorLayer #item_parent[data-inboard="1"]')
    for index in range(2):
        page.get_by_text("Фигуры", exact=True).first.click()
        page.locator('[class*="dropdowng_grid__item"]').first.click()
        page.mouse.click(box["x"] + box["width"] * (.4 + index * .05),
                         box["y"] + box["height"] * .4)
        expect(items).to_have_count(index + 1)
    first, second = [item.bounding_box() for item in items.all()]
    assert first and second
    assert min(first["x"] + first["width"], second["x"] + second["width"]) > max(first["x"], second["x"])
    before = items.evaluate_all(
        "nodes => nodes.map(n => ({id:n.dataset.id,svg:n.querySelector('svg')?.outerHTML}))"
    )
    page.mouse.click(box["x"] + box["width"] * .9, box["y"] + box["height"] * .9)
    page.keyboard.press("ControlOrMeta+a")
    toolbar = page.locator("[role=toolbar]:visible").last
    expect(toolbar).to_be_visible()
    toolbar.locator(":scope > div").nth(4).locator(":scope > #editContent").click()
    page.get_by_text(operation, exact=True).click()
    page.wait_for_function(
        """before => JSON.stringify([...document.querySelectorAll('#editorLayer #item_parent[data-inboard="1"]')]
            .map(n=>({id:n.dataset.id,svg:n.querySelector('svg')?.outerHTML}))) !== JSON.stringify(before)""",
        arg=before
    )
    page.keyboard.press("ControlOrMeta+z")
    expect(items).to_have_count(2)
    assert items.evaluate_all(
        "nodes => nodes.map(n => ({id:n.dataset.id,svg:n.querySelector('svg')?.outerHTML}))"
    ) == before, "Undo должен восстановить оба исходных объекта"
    print("BOOLEAN_ACTION_RESULT", operation)


def test_shape_color_is_keyboard_reachable(owned_editor):
    """NFR: цвет выбирается с клавиатуры с восстановлением фокуса."""
    page, _, _ = owned_editor
    page.get_by_text("Фигуры", exact=True).first.click()
    page.locator('[class*="dropdowng_grid__item"]').first.click()
    box = page.locator("#colWrapperBoard").bounding_box()
    assert box
    page.mouse.click(box["x"] + box["width"] * .5, box["y"] + box["height"] * .4)
    shape = page.locator('#editorLayer #item_parent[data-inboard="1"]')
    expect(shape).to_have_count(1)
    shape.click()
    color = page.get_by_role("button", name="Цвет заливки", exact=True).first
    expect(color).to_be_visible()
    fill = shape.locator("svg stop").first
    previous_fill = fill.evaluate("node => getComputedStyle(node).stopColor")
    visited = []
    for _ in range(40):
        page.keyboard.press("Tab")
        focus = page.evaluate(
            """() => ({
                tag: document.activeElement?.tagName,
                label: document.activeElement?.getAttribute('aria-label'),
            })"""
        )
        visited.append(focus)
        if focus["label"] == "Цвет заливки":
            break
    print("COLOR_KEYBOARD_FOCUS_PATH", visited)
    assert visited[-1]["label"] == "Цвет заливки", "Tab должен достигать действия цвета"
    expect(color).to_be_focused()
    page.keyboard.press("Enter")
    swatch = page.get_by_role("button", name="Select color accent2", exact=True)
    expect(swatch).to_be_visible()
    for _ in range(40):
        page.keyboard.press("Tab")
        if swatch.evaluate("node => document.activeElement === node"):
            break
    expect(swatch).to_be_focused()
    page.keyboard.press("Enter")
    expect(fill).not_to_have_css("stop-color", previous_fill)
    expect(color).to_be_focused()

    page.keyboard.press("Enter")
    expect(swatch).to_be_visible()
    page.keyboard.press("Escape")
    expect(swatch).not_to_be_visible()
    expect(color).to_be_focused()


@pytest.mark.parametrize("label,coordinate", [
    ("Выровнять по левому краю", "left"),
    ("По центру по горизонтали", "center"),
    ("Выровнять по правому краю", "right"),
    ("Выровнять по верхнему краю", "top"),
    ("По центру по вертикали", "middle"),
    ("Выровнять по нижнему краю", "bottom"),
    ("Равномерно по горизонтали", "spread_x"),
    ("Равномерно по вертикали", "spread_y"),
])
def test_all_object_alignment_actions(owned_editor, label, coordinate):
    """AC9: каждая команда выравнивания проверяется по видимой геометрии трёх объектов."""
    page, _, _ = owned_editor
    box = page.locator("#colWrapperBoard").bounding_box()
    assert box
    items = page.locator('#editorLayer #item_parent[data-inboard="1"]')
    for index, (x, y) in enumerate(((.25, .25), (.45, .45), (.7, .65))):
        page.get_by_text("Фигуры", exact=True).first.click()
        page.locator('[class*="dropdowng_grid__item"]').first.click()
        page.mouse.click(box["x"] + box["width"] * x, box["y"] + box["height"] * y)
        expect(items).to_have_count(index + 1)
    before = [item.bounding_box() for item in items.all()]
    assert all(before)
    page.mouse.click(box["x"] + box["width"] * .9, box["y"] + box["height"] * .9)
    page.keyboard.press("ControlOrMeta+a")
    toolbar = page.locator("[role=toolbar]:visible").last
    expect(toolbar).to_be_visible()
    toolbar.locator(":scope > div").nth(3).locator(":scope > #editContent").click()
    page.locator(f'[title="{label}"]').first.click()
    page.wait_for_function(
        """coordinate => {
            const rects=[...document.querySelectorAll('#editorLayer #item_parent[data-inboard="1"]')]
                .map(n=>n.getBoundingClientRect());
            if (rects.length!==3) return false;
            const values=rects.map(r => ({
                left:r.x, center:r.x+r.width/2, right:r.right,
                top:r.y, middle:r.y+r.height/2, bottom:r.bottom,
                spread_x:r.x, spread_y:r.y
            })[coordinate]).sort((a,b)=>a-b);
            return coordinate.startsWith('spread')
                ? Math.abs((values[1]-values[0])-(values[2]-values[1]))<=2
                : values[2]-values[0]<=2;
        }""", arg=coordinate
    )
    page.mouse.click(box["x"] + box["width"] * .9, box["y"] + box["height"] * .9)
    page.keyboard.press("ControlOrMeta+z")
    for item, original in zip(items.all(), before, strict=True):
        actual = item.bounding_box()
        assert actual and original
        assert abs(actual["x"] - original["x"]) <= 2
        assert abs(actual["y"] - original["y"]) <= 2
    print("ALIGNMENT_ACTION_RESULT", label)


@pytest.mark.parametrize("action", ["layers", "copy_format"])
def test_single_object_common_tools(owned_editor, action):
    """AC9: слой меняет порядок, кисть переносит заливку без изменения геометрии."""
    page, _, _ = owned_editor
    box = page.locator("#colWrapperBoard").bounding_box()
    assert box
    items = page.locator('#editorLayer #item_parent[data-inboard="1"]')
    for index in range(2):
        page.get_by_text("Фигуры", exact=True).first.click()
        page.locator('[class*="dropdowng_grid__item"]').first.click()
        page.mouse.click(box["x"] + box["width"] * (.3 + index * .3),
                         box["y"] + box["height"] * .4)
        expect(items).to_have_count(index + 1)
    source, target = items.nth(0), items.nth(1)
    source.click()
    if action == "layers":
        for label, relation in (
            ("Самый верх", "above"), ("Самый низ", "below"),
            ("Выше", "above"), ("Ниже", "below"),
        ):
            page.get_by_role("menuitem", name="Layer menu", exact=True).click()
            page.get_by_role("option", name=label, exact=True).click()
            page.wait_for_function(
                """([id, relation]) => {
                    const nodes=[...document.querySelectorAll('#editorLayer #item_parent[data-inboard="1"]')];
                    const source=nodes.find(n=>n.dataset.id===id), target=nodes.find(n=>n.dataset.id!==id);
                    if (!source || !target) return false;
                    const delta=Number(getComputedStyle(source).zIndex)-Number(getComputedStyle(target).zIndex);
                    return relation==='above' ? delta>0 : delta<0;
                }""", arg=[source.get_attribute("data-id"), relation]
            )
        page.get_by_role("menuitem", name="Layer menu", exact=True).click()
        page.get_by_role("option", name="Показать слои", exact=True).click()
        expect(page.get_by_text("Слои", exact=True).last).to_be_visible()
    else:
        palette = page.locator('#editorLayer #editContent[style*="background"]').first
        palette.click()
        page.get_by_role("button", name="Select color accent2", exact=True).click()
        page.keyboard.press("Escape")
        source_color = source.locator("svg stop").first.evaluate("n=>getComputedStyle(n).stopColor")
        expect(target.locator("svg stop").first).not_to_have_css("stop-color", source_color)
        target_box = target.bounding_box()
        assert target_box
        page.get_by_role("menuitem", name="Copy format", exact=True).click()
        target.click()
        expect(target.locator("svg stop").first).to_have_css("stop-color", source_color)
        after = target.bounding_box()
        assert after
        for dimension in ("x", "y", "width", "height"):
            assert abs(after[dimension] - target_box[dimension]) <= 2
    print("COMMON_TOOL_RESULT", action)
