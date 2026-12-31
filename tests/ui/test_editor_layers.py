"""UI-регрессия управления слоями объектов презентации.

Тестовые данные берутся из сохранённого ответа реального шаблона Editor. Это
позволяет проверять слой поверх валидных product DTO, не подменяя контракт
упрощёнными объектами, созданными только ради теста.
"""

from __future__ import annotations

import base64
import json
import re
from copy import deepcopy
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect

from config.settings import DATA_DIR
from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_first_chart_variant,
    click_first_shape_variant,
    click_content_tool,
    click_table_cell,
    click_text_option,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
    place_pending_item_on_board,
    set_presentation_json,
    upload_local_image,
    wait_for_presentation_json,
)
from utils.json_loader import load_json
LAYER_SAMPLE_TYPES: tuple[tuple[str, str], ...] = (
    ("text", "Текст 1"),
    ("shape", "Квадрат 1"),
    ("image", "Изображение 1"),
)
LAYER_ITEM_ID_BASE = 27_880
EXTENDED_SUPPORT_ID_OFFSET = 80
CREATED_LAYER_TYPES: tuple[tuple[str, str], ...] = (
    ("text", "Текст 1"),
    ("shape", "Квадрат 1"),
    ("image", "Изображение 1"),
    ("table", "Таблица 1"),
    ("chart", "Диаграмма 1"),
)
EXTENDED_LAYER_TYPES: tuple[tuple[str, str], ...] = (
    ("video", "Видео 1"),
    ("embed", "Встроенный элемент 1"),
    ("model3d", "3D объект 1"),
)
PERSISTED_MEDIA_LAYER_TYPES: tuple[tuple[str, str], ...] = (
    ("video", "Видео 1"),
)
SMALL_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)
SKETCHFAB_ORIGIN = "https:" + "//sketchfab.com"
GROUP_SELECTION_PATH = "M10.5 5C11.3284 5 12 5.67157 12 6.5"


def _template_payload() -> dict:
    cached = load_json(DATA_DIR / "template_json_cache" / "template_1765.json")
    payload = cached.get("api")
    assert isinstance(payload, dict), "Кэш шаблона 1765 не содержит object в поле api"
    return payload


def _first_sample(payload: dict, item_type: str) -> tuple[dict, dict]:
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if item.get("type") == item_type:
                return slide, item
    raise AssertionError(f"В шаблоне 1765 отсутствует валидный объект type={item_type}")


def _layers_inventory_payload() -> tuple[dict, dict[str, tuple[int, int]]]:
    source = _template_payload()
    payload = deepcopy(source)
    slides: list[dict] = []
    inventory: dict[str, tuple[int, int]] = {}

    for order, (item_type, _) in enumerate(LAYER_SAMPLE_TYPES, start=1):
        source_slide, source_item = _first_sample(source, item_type)
        slide = deepcopy(source_slide)
        item = deepcopy(source_item)
        item_id = LAYER_ITEM_ID_BASE + order

        item.update(
            {
                "id": item_id,
                "slideId": order,
                "zIndex": 1,
                "layerNumber": 1,
                "groupId": None,
                "parentId": None,
                "isHidden": False,
                "isLock": False,
            }
        )
        item.pop("customLayerName", None)
        if item_type == "shape":
            item["shapeType"] = "square"
        if item_type == "image" and item.get("mimeType") == "svg":
            item["mimeType"] = "image/png"

        slide.update(
            {
                "id": order,
                "order": order,
                "items": [item],
                "itemCount": 1,
                "maxLayer": 1,
                "layerNumberCounters": {},
                "isActive": order == 1,
                "isSelected": order == 1,
            }
        )
        slides.append(slide)
        inventory[item_type] = (order, item_id)

    payload.update(
        {
            "title": "27898 Layers inventory QA",
            "slides": slides,
            "maxId": LAYER_ITEM_ID_BASE + len(slides),
            "slideMaxId": len(slides),
            "groupedItems": {},
            "templateList": "[]",
            "isTemplate": False,
        }
    )
    return payload, inventory


def _visibility_layers_payload() -> tuple[
    dict,
    dict[str, tuple[int, int]],
    dict[str, tuple[int, int]],
]:
    """Создаёт отдельные слайды с целевым и видимым опорным слоем."""
    source = _template_payload()
    _, source_shape = _first_sample(source, "shape")
    payload = deepcopy(source)
    slides: list[dict] = []
    targets: dict[str, tuple[int, int]] = {}
    supports: dict[str, tuple[int, int]] = {}

    for order, (item_type, _) in enumerate(LAYER_SAMPLE_TYPES, start=1):
        source_slide, source_item = _first_sample(source, item_type)
        slide = deepcopy(source_slide)
        target_id = LAYER_ITEM_ID_BASE + 100 + order * 2
        support_id = target_id + 1
        target = deepcopy(source_item)
        target.update(
            {
                "id": target_id,
                "slideId": order,
                "zIndex": 1,
                "layerNumber": 1,
                "groupId": None,
                "parentId": None,
                "isHidden": False,
                "isLock": False,
            }
        )
        target.pop("customLayerName", None)
        if item_type == "shape":
            target["shapeType"] = "square"
        if item_type == "image" and target.get("mimeType") == "svg":
            target["mimeType"] = "image/png"

        support = deepcopy(source_shape)
        support.update(
            {
                "id": support_id,
                "slideId": order,
                "zIndex": 2,
                "layerNumber": 2,
                "top": 760,
                "left": 1160,
                "groupId": None,
                "parentId": None,
                "isHidden": False,
                "isLock": False,
            }
        )
        support.pop("customLayerName", None)
        support["shapeType"] = "square"
        counters = {item_type: 1, "shape": 1}
        if item_type == "shape":
            counters["shape"] = 2
        slide.update(
            {
                "id": order,
                "order": order,
                "items": [target, support],
                "itemCount": 2,
                "maxLayer": 2,
                "layerNumberCounters": counters,
                "isActive": order == 1,
                "isSelected": order == 1,
            }
        )
        slides.append(slide)
        targets[item_type] = (order, target_id)
        supports[item_type] = (order, support_id)

    payload.update(
        {
            "title": "27898 Layer visibility QA",
            "slides": slides,
            "maxId": max(item_id for _, item_id in supports.values()),
            "slideMaxId": len(slides),
            "groupedItems": {},
            "templateList": "[]",
            "isTemplate": False,
        }
    )
    return payload, targets, supports


def _empty_layer_payload() -> dict:
    source = _template_payload()
    payload = deepcopy(source)
    slide = deepcopy(source["slides"][0])
    slide.update(
        {
            "id": 1,
            "order": 1,
            "items": [],
            "itemCount": 0,
            "maxLayer": 0,
            "layerNumberCounters": {},
            "isActive": True,
            "isSelected": True,
        }
    )
    payload.update(
        {
            "title": "27898 Empty layer QA",
            "slides": [slide],
            "maxId": 0,
            "slideMaxId": 1,
            "groupedItems": {},
            "templateList": "[]",
            "isTemplate": False,
        }
    )
    return payload


def _text_layers_payload(count: int) -> tuple[dict, tuple[int, ...]]:
    source = _template_payload()
    source_slide, source_text = _first_sample(source, "text")
    payload = deepcopy(source)
    slide = deepcopy(source_slide)
    item_ids = tuple(LAYER_ITEM_ID_BASE + 10 + offset for offset in range(1, count + 1))
    items: list[dict] = []
    for layer_number, item_id in enumerate(item_ids, start=1):
        item = deepcopy(source_text)
        item.update(
            {
                "id": item_id,
                "slideId": 1,
                "zIndex": layer_number,
                "layerNumber": layer_number,
                "top": 160 + layer_number * 180,
                "left": 160 + layer_number * 320,
                "groupId": None,
                "parentId": None,
                "isHidden": False,
                "isLock": False,
            }
        )
        item.pop("customLayerName", None)
        items.append(item)

    slide.update(
        {
            "id": 1,
            "order": 1,
            "items": items,
            "itemCount": len(items),
            "maxLayer": len(items),
            "layerNumberCounters": {"text": len(items)},
            "isActive": True,
            "isSelected": True,
        }
    )
    payload.update(
        {
            "title": f"27898 {count} text layers QA",
            "slides": [slide],
            "maxId": max(item_ids),
            "slideMaxId": 1,
            "groupedItems": {},
            "templateList": "[]",
            "isTemplate": False,
        }
    )
    return payload, item_ids


def _two_text_layers_payload() -> tuple[dict, tuple[int, int]]:
    payload, item_ids = _text_layers_payload(2)
    return payload, (item_ids[0], item_ids[1])


def _three_text_layers_payload() -> tuple[dict, tuple[int, int, int]]:
    payload, item_ids = _text_layers_payload(3)
    return payload, (item_ids[0], item_ids[1], item_ids[2])


def _visibility_support_payload() -> tuple[dict, int]:
    payload, (support_item_id,) = _text_layers_payload(1)
    # Опорный слой вынесен из области, куда Editor создаёт таблицу или диаграмму:
    # после reload его можно выбрать настоящим пользовательским кликом.
    support = payload["slides"][0]["items"][0]
    support.update({"top": 760, "left": 1160, "zIndex": 999})
    payload["title"] = "27898 Layer visibility support QA"
    # ItemStore использует maxId как ID следующего созданного объекта.
    payload["maxId"] = support_item_id + 1
    return payload, support_item_id


def _single_named_text_layer_payload() -> tuple[dict, int]:
    payload, (item_id, _) = _two_text_layers_payload()
    item = payload["slides"][0]["items"][0]
    item["customLayerName"] = "T27898 independent layer"
    payload["slides"][0].update(
        {
            "items": [item],
            "itemCount": 1,
            "maxLayer": 1,
            "layerNumberCounters": {"text": 1},
        }
    )
    payload["maxId"] = item_id + 1
    payload["title"] = "27898 Duplicate layer independence QA"
    return payload, item_id


def _extended_layers_payload() -> tuple[dict, dict[str, tuple[int, int]]]:
    source = _template_payload()
    source_slide, source_shape = _first_sample(source, "shape")
    payload = deepcopy(source)
    slides: list[dict] = []
    inventory: dict[str, tuple[int, int]] = {}

    for order, (item_type, _) in enumerate(EXTENDED_LAYER_TYPES, start=1):
        item_id = LAYER_ITEM_ID_BASE + 40 + order
        item = deepcopy(source_shape)
        item.update(
            {
                "id": item_id,
                "slideId": order,
                "type": item_type,
                "top": 180,
                "left": 220,
                "width": 520,
                "height": 320,
                "zIndex": 1,
                "layerNumber": 1,
                "groupId": None,
                "parentId": None,
                "isHidden": False,
                "isLock": False,
                "newItem": False,
            }
        )
        item.pop("customLayerName", None)
        item.pop("shapeType", None)

        if item_type == "video":
            item.update(
                {
                    "angleUnit": "px",
                    "videoId": "t27898-video",
                    "videoUrl": None,
                    "videoThumbnail": None,
                    "startTimeVideo": 0,
                    "source": "youtube",
                    "loop": False,
                    "autoplay": False,
                    "sound": False,
                    "options": ["opacity", "shadow", "borderRadius"],
                }
            )
        elif item_type == "embed":
            item.update(
                {
                    "name": "T27898 Sketchfab layer",
                    "service": "sketchfab",
                    "link": f"{SKETCHFAB_ORIGIN}/3d-models/t27898-layer",
                    "uid": "t27898-layer",
                    "backgroundColor": "accent1",
                    "media": f"data:image/png;base64,{SMALL_PNG_B64}",
                    "cameraPosition": None,
                    "gradient": {
                        "startColor": "accent1",
                        "endColor": "accent2",
                        "angle": 180,
                        "isGradient": False,
                    },
                    "options": [
                        "backgroundColor",
                        "border",
                        "opacity",
                        "shadow",
                        "borderRadius",
                    ],
                }
            )
        else:
            item.update(
                {
                    "uid": "t27898-empty-model",
                    "backgroundColor": "accent1",
                    "media": f"data:image/png;base64,{SMALL_PNG_B64}",
                    "cameraPosition": [0.2, 0.3, -1],
                    "cameraTarget": [0, 0, 0],
                    "cameraQuaternion": None,
                    "set3dCameraTarget": [0, 0, 0],
                    "gradient": {
                        "startColor": "accent1",
                        "endColor": "accent2",
                        "angle": 180,
                        "isGradient": False,
                    },
                    "options": ["opacity"],
                }
            )

        support = deepcopy(source_shape)
        support.update(
            {
                "id": LAYER_ITEM_ID_BASE + EXTENDED_SUPPORT_ID_OFFSET + order,
                "slideId": order,
                "top": 760,
                "left": 1160,
                "zIndex": 2,
                "layerNumber": 1,
                "groupId": None,
                "parentId": None,
                "isHidden": False,
                "isLock": False,
            }
        )
        support.pop("customLayerName", None)

        slide = deepcopy(source_slide)
        slide.update(
            {
                "id": order,
                "order": order,
                "items": [item, support],
                "itemCount": 2,
                "maxLayer": 2,
                "layerNumberCounters": {item_type: 1, "shape": 1},
                "isActive": order == 1,
                "isSelected": order == 1,
            }
        )
        slides.append(slide)
        inventory[item_type] = (order, item_id)

    payload.update(
        {
            "title": "27898 Extended layers QA",
            "slides": slides,
            "maxId": LAYER_ITEM_ID_BASE + EXTENDED_SUPPORT_ID_OFFSET + len(slides) + 1,
            "slideMaxId": len(slides) + 1,
            "groupedItems": {},
            "templateList": "[]",
            "isTemplate": False,
        }
    )
    return payload, inventory


def _non_groupable_pair_payload(item_type: str) -> tuple[dict, tuple[int, int]]:
    source = _template_payload()
    source_slide, source_text = _first_sample(source, "text")
    payload = deepcopy(source)
    text_id = LAYER_ITEM_ID_BASE + 70
    restricted_id = text_id + 1
    text = deepcopy(source_text)
    text.update(
        {
            "id": text_id,
            "slideId": 1,
            "top": 160,
            "left": 160,
            "zIndex": 1,
            "layerNumber": 1,
            "parentId": None,
            "groupId": None,
        }
    )
    if item_type in {"table", "chart"}:
        _, source_restricted = _first_sample(source, item_type)
        restricted = deepcopy(source_restricted)
        if item_type == "chart" and isinstance(restricted.get("chartData"), dict):
            restricted["chartData"] = json.dumps(
                restricted["chartData"], ensure_ascii=False
            )
    else:
        extended_payload, extended_inventory = _extended_layers_payload()
        slide_id, model_id = extended_inventory["model3d"]
        restricted = deepcopy(
            next(
                item
                for slide in extended_payload["slides"]
                if int(slide["id"]) == slide_id
                for item in slide["items"]
                if int(item["id"]) == model_id
            )
        )
    restricted.update(
        {
            "id": restricted_id,
            "slideId": 1,
            "top": 460,
            "left": 560,
            "zIndex": 2,
            "layerNumber": 1,
            "parentId": None,
            "groupId": None,
            "isHidden": False,
            "isLock": False,
        }
    )
    slide = deepcopy(source_slide)
    slide.update(
        {
            "id": 1,
            "order": 1,
            "items": [text, restricted],
            "itemCount": 2,
            "maxLayer": 2,
            "layerNumberCounters": {"text": 1, item_type: 1},
            "isActive": True,
            "isSelected": True,
        }
    )
    payload.update(
        {
            "title": f"27898 Non-groupable {item_type} pair QA",
            "slides": [slide],
            "maxId": restricted_id + 1,
            "slideMaxId": 2,
            "groupedItems": {},
            "templateList": "[]",
            "isTemplate": False,
        }
    )
    return payload, (text_id, restricted_id)


@pytest.fixture(scope="function")
def editor_layers_presentation(api_client, auth_token) -> tuple[int, dict[str, tuple[int, int]]]:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload, inventory = _layers_inventory_payload()
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    yield presentation_id, inventory
    delete_presentation(api_client, auth_token, presentation_id)


@pytest.fixture(scope="function")
def editor_visibility_layers_presentation(api_client, auth_token) -> tuple[
    int,
    dict[str, tuple[int, int]],
    dict[str, tuple[int, int]],
]:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload, targets, supports = _visibility_layers_payload()
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    yield presentation_id, targets, supports
    delete_presentation(api_client, auth_token, presentation_id)


@pytest.fixture(scope="function")
def editor_empty_layer_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    set_presentation_json(api_client, auth_token, presentation_id, _empty_layer_payload())
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


@pytest.fixture(scope="function")
def editor_two_text_layers_presentation(api_client, auth_token) -> tuple[int, tuple[int, int]]:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload, item_ids = _two_text_layers_payload()
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    yield presentation_id, item_ids
    delete_presentation(api_client, auth_token, presentation_id)


@pytest.fixture(scope="function")
def editor_three_text_layers_presentation(api_client, auth_token) -> tuple[int, tuple[int, int, int]]:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload, item_ids = _three_text_layers_payload()
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    yield presentation_id, item_ids
    delete_presentation(api_client, auth_token, presentation_id)


@pytest.fixture(scope="function")
def editor_visibility_support_presentation(api_client, auth_token) -> tuple[int, int]:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload, support_item_id = _visibility_support_payload()
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    yield presentation_id, support_item_id
    delete_presentation(api_client, auth_token, presentation_id)


@pytest.fixture(scope="function")
def editor_duplicate_layer_presentation(api_client, auth_token) -> tuple[int, int]:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload, item_id = _single_named_text_layer_payload()
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    yield presentation_id, item_id
    delete_presentation(api_client, auth_token, presentation_id)


@pytest.fixture(scope="function")
def editor_extended_layers_presentation(
    api_client, auth_token
) -> tuple[int, dict[str, tuple[int, int]]]:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload, inventory = _extended_layers_payload()
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    yield presentation_id, inventory
    delete_presentation(api_client, auth_token, presentation_id)


@pytest.fixture(scope="function")
def editor_non_groupable_pair_presentation(
    request, api_client, auth_token
) -> tuple[int, tuple[int, int]]:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    payload, item_ids = _non_groupable_pair_payload(str(request.param))
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    yield presentation_id, item_ids
    delete_presentation(api_client, auth_token, presentation_id)


def _activate_slide(page: Page, slide_id: int, order: int | None = None) -> None:
    slide_order = slide_id if order is None else order
    thumbnail = page.locator(
        f'#slide-list-container div[data-id="{slide_id}"][data-order="{slide_order}"]'
    )
    expect(thumbnail).to_have_count(1, timeout=10_000)
    expect(thumbnail).to_be_visible(timeout=10_000)
    thumbnail.click()


def _board_item(page: Page, item_id: int):
    return page.locator(
        '#editorLayer #board[data-cur-board="current"] '
        f'#item_parent[data-id="{item_id}"]'
    )


def _open_layers_panel(page: Page) -> None:
    show_layers = page.get_by_role("option", name="Показать слои", exact=True)
    layer_menu = page.get_by_role("menuitem", name="Layer menu", exact=True)
    if layer_menu.count() == 0:
        board = page.locator('#editorLayer #board[data-cur-board="current"]')
        expect(board).to_be_visible(timeout=10_000)
        bounds = board.bounding_box()
        assert bounds is not None, "Текущий слайд не имеет geometry"
        board.dispatch_event(
            "contextmenu",
            {"button": 2, "clientX": bounds["x"] + 8, "clientY": bounds["y"] + 8},
        )
    else:
        layer_menu.click(trial=True)
        layer_menu.click()
    expect(show_layers).to_have_count(1, timeout=10_000)
    show_layers.click(trial=True)
    show_layers.click()
    expect(page.get_by_text("Слои", exact=True)).to_be_visible(timeout=10_000)


def _layer_title(page: Page, display_name: str):
    title = page.locator('[class*="layersMenuWorkingArea"]:visible').locator(
        f'span[title="{display_name}"]'
    )
    expect(title).to_have_count(1, timeout=10_000)
    return title


def _layer_row(page: Page, display_name: str):
    title = _layer_title(page, display_name)
    row = title.locator("..")
    expect(row).to_have_count(1, timeout=10_000)
    expect(row).to_have_attribute("role", "button", timeout=10_000)
    expect(row).to_be_visible(timeout=10_000)
    return row


def _layer_context_action(page: Page, display_name: str, action: str) -> None:
    _layer_row(page, display_name).click(button="right")
    layer_actions = page.locator(".sideMenuHandler").filter(
        has_text="Слои"
    )
    expect(layer_actions).to_have_count(1, timeout=10_000)
    layer_actions.hover()
    action_item = page.get_by_text(action, exact=True)
    expect(action_item).to_have_count(1, timeout=10_000)
    action_item.click(trial=True)
    action_item.click()


def _layer_root_context_action(page: Page, display_name: str, action: str) -> None:
    _layer_row(page, display_name).click(button="right")
    action_item = page.get_by_text(action, exact=True)
    expect(action_item).to_have_count(1, timeout=10_000)
    action_item.click(trial=True)
    action_item.click()


def _group_selection_toolbar_button(page: Page):
    button = page.locator(
        '#editContent:has(> svg[viewBox="0 0 18 18"] '
        f'> path[d^="{GROUP_SELECTION_PATH}"])'
    )
    expect(button).to_have_count(1, timeout=10_000)
    expect(button).to_be_visible(timeout=10_000)
    return button


def _layer_lock_button(page: Page, display_name: str):
    button = _layer_row(page, display_name).locator(
        '[role="button"][class*="lockButton"]'
    )
    expect(button).to_have_count(1, timeout=10_000)
    expect(button).to_be_visible(timeout=10_000)
    return button


def _layer_visibility_button(page: Page, display_name: str):
    button = _layer_row(page, display_name).locator(
        '[role="button"][class*="visibilityButton"]'
    )
    expect(button).to_have_count(1, timeout=10_000)
    expect(button).to_be_visible(timeout=10_000)
    return button


def _layer_drag_handle(page: Page, display_name: str):
    handle = _layer_row(page, display_name).locator('[class*="dragHandle"]')
    expect(handle).to_have_count(1, timeout=10_000)
    expect(handle).to_be_visible(timeout=10_000)
    return handle


def _global_layer_button(page: Page, control: str):
    class_name = {
        "lock": "lockButton",
        "visibility": "visibilityButton",
    }[control]
    button = page.locator('[class*="globalLayerControls"]:visible').locator(
        f'[role="button"][class*="{class_name}"]'
    )
    expect(button).to_have_count(1, timeout=10_000)
    expect(button).to_be_visible(timeout=10_000)
    return button


def _layer_name_input(page: Page):
    name_input = page.locator(
        'input[class*="itemTitleInput"][maxlength="50"]'
    )
    expect(name_input).to_have_count(1, timeout=10_000)
    return name_input


def _visible_selection_count(page: Page) -> int:
    return page.evaluate(
        """() => {
            const board = document.querySelector('#editorLayer [data-cur-board="current"]');
            if (!board) return 0;
            const selectionLayer = Array.from(board.children).find(
                child => getComputedStyle(child).zIndex === '800',
            );
            if (!selectionLayer) return 0;
            return Array.from(selectionLayer.querySelectorAll(':scope > .selection'))
                .filter(node => {
                    const rect = node.getBoundingClientRect();
                    const css = getComputedStyle(node);
                    return rect.width > 0 && rect.height > 0
                        && css.visibility !== 'hidden' && css.display !== 'none';
                }).length;
        }"""
    )


def _visible_selection_tool_count(page: Page) -> int:
    return page.evaluate(
        """() => Array.from(
            document.querySelectorAll(
                '#editorLayer [data-cur-board="current"] [data-testid$="-resize"]',
            ),
        ).filter(node => {
            const rect = node.getBoundingClientRect();
            const css = getComputedStyle(node);
            return rect.width > 0 && rect.height > 0
                && css.visibility !== 'hidden' && css.display !== 'none';
        }).length"""
    )


def _wait_visible_selection_count(page: Page, expected_count: int) -> None:
    page.wait_for_function(
        """expected => {
            const board = document.querySelector('#editorLayer [data-cur-board="current"]');
            if (!board) return false;
            const selectionLayer = Array.from(board.children).find(
                child => getComputedStyle(child).zIndex === '800',
            );
            if (!selectionLayer) return expected === 0;
            const visible = Array.from(
                selectionLayer.querySelectorAll(':scope > .selection'),
            ).filter(node => {
                const rect = node.getBoundingClientRect();
                const css = getComputedStyle(node);
                return rect.width > 0 && rect.height > 0
                    && css.visibility !== 'hidden' && css.display !== 'none';
            });
            return visible.length === expected;
        }""",
        arg=expected_count,
        timeout=10_000,
    )
    assert _visible_selection_count(page) == expected_count


def _clear_selection_on_board(page: Page) -> None:
    board = page.locator('#editorLayer #board[data-cur-board="current"]')
    expect(board).to_have_count(1, timeout=10_000)
    expect(board).to_be_visible(timeout=10_000)
    board.click(position={"x": 8, "y": 8}, trial=True)
    board.click(position={"x": 8, "y": 8})
    _wait_visible_selection_count(page, 0)


def _write_small_png(tmp_path: Path) -> Path:
    path = tmp_path / "t27898-layer-image.png"
    path.write_bytes(base64.b64decode(SMALL_PNG_B64))
    return path


def _is_created_type(item: dict, content_type: str) -> bool:
    if content_type == "table":
        return item.get("type") == "table" or (
            item.get("type") == "chart" and item.get("chartType") == "table"
        )
    if content_type == "chart":
        return item.get("type") == "chart" and item.get("chartType") != "table"
    return item.get("type") == content_type


def _create_content(page: Page, content_type: str, tmp_path: Path) -> None:
    tool_type = "media" if content_type == "image" else content_type
    click_content_tool(page, tool_type)
    if content_type == "text":
        click_text_option(page, "Основной текст")
    elif content_type == "shape":
        click_first_shape_variant(page)
        place_pending_item_on_board(page)
    elif content_type == "image":
        upload_local_image(page, _write_small_png(tmp_path))
    elif content_type == "table":
        click_table_cell(page, row=2, column=2)
    elif content_type == "chart":
        click_first_chart_variant(page)
    else:  # pragma: no cover - список параметров ограничен CREATED_LAYER_TYPES
        raise AssertionError(f"Неизвестный content_type={content_type}")


def _create_content_and_readback(
    page: Page,
    api_client,
    auth_token,
    presentation_id: int,
    content_type: str,
    tmp_path: Path,
    *,
    slide_id: int = 1,
) -> dict:
    _create_content(page, content_type, tmp_path)
    persisted = wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: any(
            _is_created_type(item, content_type)
            for item in next(
                (slide for slide in payload.get("slides", []) if int(slide.get("id", -1)) == slide_id),
                {"items": []},
            ).get("items", [])
        ),
        description=f"слой {content_type} создан и сохранён",
    )
    slide = next(
        (slide for slide in persisted["slides"] if int(slide.get("id", -1)) == slide_id),
        None,
    )
    assert slide is not None, f"Не найден slide {slide_id} после создания {content_type}"
    matches = [
        item
        for item in slide["items"]
        if _is_created_type(item, content_type)
    ]
    assert len(matches) == 1, f"{content_type}: ожидался один слой, получено {len(matches)}"
    return matches[0]


def _persisted_item(payload: dict, item_id: int) -> dict | None:
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if int(item.get("id", -1)) == item_id:
                return item
    return None


def _two_text_title_order(page: Page) -> list[str]:
    titles = page.locator('span[title="Текст 1"], span[title="Текст 2"]')
    expect(titles).to_have_count(2, timeout=10_000)
    return [text.strip() for text in titles.all_inner_texts()]


def _visible_layer_titles(page: Page) -> list[str]:
    return page.locator(
        '[class*="layersMenuWorkingArea"]:visible span[title]'
    ).evaluate_all(
        "nodes => nodes.map(node => node.getAttribute('title')).filter(Boolean)"
    )


def _duplicate_slide_via_context_menu(page: Page, slide_id: int, order: int) -> None:
    thumbnail = page.locator(
        f'#slide-list-container div[data-id="{slide_id}"][data-order="{order}"]'
    )
    expect(thumbnail).to_have_count(1, timeout=10_000)
    thumbnail.click(button="right")
    duplicate = page.get_by_text("Дублировать", exact=True)
    expect(duplicate).to_have_count(1, timeout=10_000)
    duplicate.click(trial=True)
    duplicate.click()


@allure.feature("Editor layers")
@allure.story("Layers panel exposes seeded Editor object types")
def test_layers_panel_lists_seeded_object_types_on_separate_slides(
    authed_page: Page,
    ui_base_url,
    editor_layers_presentation,
):
    presentation_id, inventory = editor_layers_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )

    first_type, first_name = LAYER_SAMPLE_TYPES[0]
    first_slide_id, first_item_id = inventory[first_type]
    _activate_slide(authed_page, first_slide_id)
    first_item = _board_item(authed_page, first_item_id)
    expect(first_item).to_be_visible(timeout=10_000)
    first_item.click(trial=True)
    first_item.click()
    _open_layers_panel(authed_page)
    expect(_layer_title(authed_page, first_name)).to_be_visible(timeout=10_000)

    mismatches: list[str] = []
    for item_type, expected_name in LAYER_SAMPLE_TYPES[1:]:
        slide_id, item_id = inventory[item_type]
        _activate_slide(authed_page, slide_id)
        try:
            expect(_board_item(authed_page, item_id)).to_be_visible(timeout=10_000)
            expect(_layer_title(authed_page, expected_name)).to_be_visible(timeout=10_000)
        except AssertionError as exc:
            mismatches.append(f"{item_type}: {exc}")

    assert not mismatches, "Не совпала layer-проекция:\n" + "\n".join(mismatches)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Objects created by the current Editor are exposed as layers")
@pytest.mark.parametrize(
    ("content_type", "expected_name"),
    [
        pytest.param("table", "Таблица 1", id="table"),
        pytest.param("chart", "Диаграмма 1", id="chart"),
    ],
)
def test_created_complex_content_is_persisted_and_listed_as_layer(
    authed_page: Page,
    ui_base_url,
    editor_empty_layer_presentation,
    api_client,
    auth_token,
    content_type: str,
    expected_name: str,
):
    presentation_id = editor_empty_layer_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )

    click_content_tool(authed_page, content_type)
    if content_type == "table":
        click_table_cell(authed_page, row=2, column=2)
    else:
        click_first_chart_variant(authed_page)

    def is_target(item: dict) -> bool:
        if content_type == "table":
            return item.get("type") == "table" or (
                item.get("type") == "chart" and item.get("chartType") == "table"
            )
        return item.get("type") == "chart" and item.get("chartType") != "table"

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: any(is_target(item) for item in payload.get("slides", [{}])[0].get("items", [])),
        description=f"созданный через UI объект {content_type} сохранён",
    )
    target_items = [
        item
        for item in persisted["slides"][0]["items"]
        if is_target(item)
    ]
    assert len(target_items) == 1, (
        f"Ожидался один объект {content_type}, получено {len(target_items)}"
    )

    target = _board_item(authed_page, int(target_items[0]["id"]))
    expect(target).to_be_visible(timeout=10_000)
    target.click(trial=True)
    target.click()
    _open_layers_panel(authed_page)
    expect(_layer_title(authed_page, expected_name)).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Hidden layers are not selectable and can be restored")
@pytest.mark.parametrize(
    ("content_type", "expected_name"),
    [pytest.param(*row, id=row[0]) for row in LAYER_SAMPLE_TYPES],
)
def test_layer_visibility_transition_for_each_primary_object_type(
    authed_page: Page,
    ui_base_url,
    editor_visibility_layers_presentation,
    api_client,
    auth_token,
    content_type: str,
    expected_name: str,
):
    presentation_id, targets, supports = editor_visibility_layers_presentation
    slide_id, item_id = targets[content_type]
    _, support_item_id = supports[content_type]
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    _activate_slide(authed_page, slide_id, slide_id)
    board_item = _board_item(authed_page, item_id)
    support_item = _board_item(authed_page, support_item_id)
    expect(board_item).to_be_visible(timeout=10_000)
    expect(support_item).to_be_visible(timeout=10_000)
    support_item.click(trial=True)
    support_item.click()
    _open_layers_panel(authed_page)

    _layer_context_action(authed_page, expected_name, "Скрыть")
    expect(board_item).to_be_hidden(timeout=10_000)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            (persisted := _persisted_item(payload, item_id)) is not None
            and persisted.get("isHidden") is True
        ),
        description=f"{content_type}: скрытие сохранено перед reload",
    )
    support_item.click(trial=True)
    support_item.click()
    _open_layers_panel(authed_page)
    expect(_layer_row(authed_page, expected_name)).to_have_class(
        re.compile("layerRowHidden"), timeout=10_000
    )

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, slide_id, slide_id)
    expect(_board_item(authed_page, item_id)).to_be_hidden(timeout=10_000)
    expect(_board_item(authed_page, support_item_id)).to_be_visible(timeout=10_000)
    support_item.click(trial=True)
    support_item.click()
    _open_layers_panel(authed_page)
    _layer_context_action(authed_page, expected_name, "Открыть")
    expect(board_item).to_be_visible(timeout=10_000)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            (persisted := _persisted_item(payload, item_id)) is not None
            and persisted.get("isHidden") is False
        ),
        description=f"{content_type}: показ сохранён перед финальным reload",
    )
    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, slide_id, slide_id)
    expect(_board_item(authed_page, item_id)).to_be_visible(timeout=10_000)
    support_item.click(trial=True)
    support_item.click()
    _open_layers_panel(authed_page)
    expect(_layer_row(authed_page, expected_name)).not_to_have_class(
        re.compile("layerRowHidden"), timeout=10_000
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Text layer visibility persists across editor reload")
def test_text_layer_visibility_round_trip_persists_across_reload(
    authed_page: Page,
    ui_base_url,
    editor_two_text_layers_presentation,
):
    presentation_id, (target_item_id, support_item_id) = editor_two_text_layers_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    target_item = _board_item(authed_page, target_item_id)
    support_item = _board_item(authed_page, support_item_id)
    expect(target_item).to_be_visible(timeout=10_000)
    expect(support_item).to_be_visible(timeout=10_000)
    support_item.click(trial=True)
    support_item.click()
    _open_layers_panel(authed_page)

    _layer_context_action(authed_page, "Текст 1", "Скрыть")
    expect(target_item).to_be_hidden(timeout=10_000)
    expect(_layer_row(authed_page, "Текст 1")).to_have_class(
        re.compile("layerRowHidden"), timeout=10_000
    )

    authed_page.reload(wait_until="domcontentloaded")
    expect(_board_item(authed_page, target_item_id)).to_be_hidden(timeout=10_000)
    expect(_board_item(authed_page, support_item_id)).to_be_visible(timeout=10_000)

    support_item.click(trial=True)
    support_item.click()
    _open_layers_panel(authed_page)
    expect(_layer_row(authed_page, "Текст 1")).to_have_class(
        re.compile("layerRowHidden"), timeout=10_000
    )
    _layer_context_action(authed_page, "Текст 1", "Открыть")
    expect(target_item).to_be_visible(timeout=10_000)
    expect(_layer_row(authed_page, "Текст 1")).not_to_have_class(
        re.compile("layerRowHidden"), timeout=10_000
    )

    authed_page.reload(wait_until="domcontentloaded")
    expect(_board_item(authed_page, target_item_id)).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Created table and chart visibility persist across editor reload")
@pytest.mark.parametrize(
    ("content_type", "expected_name"),
    [
        pytest.param("table", "Таблица 1", id="table"),
        pytest.param("chart", "Диаграмма 1", id="chart"),
    ],
)
def test_created_complex_layer_visibility_round_trip_persists_across_reload(
    authed_page: Page,
    ui_base_url,
    editor_visibility_support_presentation,
    api_client,
    auth_token,
    tmp_path: Path,
    content_type: str,
    expected_name: str,
):
    presentation_id, support_item_id = editor_visibility_support_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    target = _create_content_and_readback(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        content_type,
        tmp_path,
    )
    target_item_id = int(target["id"])
    assert target_item_id != support_item_id, "Fixture collision: target получил ID опорного слоя"
    target_item = _board_item(authed_page, target_item_id)
    support_item = _board_item(authed_page, support_item_id)
    expect(target_item).to_be_visible(timeout=10_000)
    expect(support_item).to_be_visible(timeout=10_000)
    target_item.click(trial=True)
    target_item.click()
    _open_layers_panel(authed_page)

    _layer_context_action(authed_page, expected_name, "Скрыть")
    expect(target_item).to_be_hidden(timeout=10_000)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, target_item_id) or {}).get("isHidden")
        is True,
        description=f"{content_type}: скрытие сохранено перед reload",
    )
    support_item.click(trial=True)
    support_item.click()
    _open_layers_panel(authed_page)
    expect(_layer_row(authed_page, expected_name)).to_have_class(
        re.compile("layerRowHidden"), timeout=10_000
    )

    authed_page.reload(wait_until="domcontentloaded")
    expect(_board_item(authed_page, target_item_id)).to_be_hidden(timeout=10_000)
    expect(_board_item(authed_page, support_item_id)).to_be_visible(timeout=10_000)
    support_item.click(trial=True)
    support_item.click()
    _open_layers_panel(authed_page)
    expect(_layer_row(authed_page, expected_name)).to_have_class(
        re.compile("layerRowHidden"), timeout=10_000
    )
    _layer_context_action(authed_page, expected_name, "Открыть")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, target_item_id) or {}).get("isHidden")
        is False,
        description=f"{content_type}: показ сохранён перед финальным reload",
    )
    expect(target_item).to_be_visible(timeout=10_000)

    authed_page.reload(wait_until="domcontentloaded")
    expect(_board_item(authed_page, target_item_id)).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Video layer visibility persists across editor reload")
@pytest.mark.parametrize(
    ("item_type", "layer_name"),
    [pytest.param(*row, id=row[0]) for row in PERSISTED_MEDIA_LAYER_TYPES],
)
def test_media_layer_visibility_round_trip_persists_across_reload(
    authed_page: Page,
    ui_base_url,
    editor_extended_layers_presentation,
    api_client,
    auth_token,
    tmp_path: Path,
    item_type: str,
    layer_name: str,
):
    presentation_id, targets = editor_extended_layers_presentation
    slide_id, target_item_id = targets[item_type]
    authed_page.route(
        "**/static/cloud/3dmodels/t27898-empty-model/scene.gltf",
        lambda route: route.fulfill(
            status=200,
            content_type="model/gltf+json",
            body='{"asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[]}],"nodes":[]}',
        ),
    )
    authed_page.route(
        f"{SKETCHFAB_ORIGIN}/**",
        lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body="<html><body>T27898 isolated Sketchfab fixture</body></html>",
        ),
    )
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    _activate_slide(authed_page, slide_id, slide_id)
    target_item = _board_item(authed_page, target_item_id)
    expect(target_item).to_be_visible(timeout=10_000)
    target_box = target_item.bounding_box()
    assert target_box is not None, "Media item не имеет geometry для пользовательского выбора"
    target_position = {
        "x": max(8, target_box["width"] - 8),
        "y": max(8, target_box["height"] - 8),
    }
    target_item.click(position=target_position, trial=True)
    target_item.click(position=target_position)
    _open_layers_panel(authed_page)

    _layer_context_action(authed_page, layer_name, "Скрыть")
    expect(target_item).to_be_hidden(timeout=10_000)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            (persisted := _persisted_item(payload, target_item_id)) is not None
            and persisted.get("isHidden") is True
        ),
        description=f"{item_type}: скрытие сохранено перед reload",
    )
    expect(_layer_row(authed_page, layer_name)).to_have_class(
        re.compile("layerRowHidden"), timeout=10_000
    )

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, slide_id, slide_id)
    expect(_board_item(authed_page, target_item_id)).to_be_hidden(timeout=10_000)
    support_item = _board_item(
        authed_page,
        LAYER_ITEM_ID_BASE + EXTENDED_SUPPORT_ID_OFFSET + slide_id,
    )
    expect(support_item).to_be_visible(timeout=10_000)
    support_item.click(trial=True)
    support_item.click()
    _open_layers_panel(authed_page)
    _layer_context_action(authed_page, layer_name, "Открыть")
    expect(target_item).to_be_visible(timeout=10_000)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            (persisted := _persisted_item(payload, target_item_id)) is not None
            and persisted.get("isHidden") is False
        ),
        description=f"{item_type}: показ сохранён перед финальным reload",
    )

    authed_page.reload(wait_until="domcontentloaded")
    expect(_board_item(authed_page, target_item_id)).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Locked layers remain visible but cannot be selected")
@pytest.mark.parametrize(
    ("content_type", "expected_name"),
    [pytest.param(*row, id=row[0]) for row in CREATED_LAYER_TYPES],
)
def test_layer_lock_transition_for_each_primary_object_type(
    authed_page: Page,
    ui_base_url,
    editor_empty_layer_presentation,
    api_client,
    auth_token,
    tmp_path: Path,
    content_type: str,
    expected_name: str,
):
    presentation_id = editor_empty_layer_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    item = _create_content_and_readback(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        content_type,
        tmp_path,
    )
    item_id = int(item["id"])
    board_item = _board_item(authed_page, item_id)
    expect(board_item).to_be_visible(timeout=10_000)
    _wait_visible_selection_count(authed_page, 1)
    _open_layers_panel(authed_page)

    lock_button = _layer_lock_button(authed_page, expected_name)
    lock_button.click(trial=True)
    lock_button.click()
    expect(board_item).to_be_visible(timeout=10_000)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: any(
            int(candidate.get("id", -1)) == item_id and candidate.get("isLock") is True
            for candidate in payload.get("slides", [{}])[0].get("items", [])
        ),
        description=f"{content_type}: isLock=true сохранён",
    )
    assert _visible_selection_tool_count(authed_page) == 0, (
        f"{content_type}: после блокировки инструменты объекта остались видимыми"
    )
    _clear_selection_on_board(authed_page)
    authed_page.keyboard.press("Meta+A")
    _wait_visible_selection_count(authed_page, 0)

    authed_page.reload(wait_until="domcontentloaded")
    board_item = _board_item(authed_page, item_id)
    expect(board_item).to_be_visible(timeout=10_000)
    bounds = board_item.bounding_box()
    assert bounds is not None, f"{content_type}: объект не имеет geometry после reload"
    authed_page.mouse.click(bounds["x"] + 6, bounds["y"] + 6)
    _wait_visible_selection_count(authed_page, 0)
    assert _visible_selection_tool_count(authed_page) == 0
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Locked layer cannot be selected from the Layers panel")
def test_locked_layer_cannot_be_selected_from_layers_panel(
    authed_page: Page,
    ui_base_url,
    editor_empty_layer_presentation,
    api_client,
    auth_token,
    tmp_path: Path,
):
    presentation_id = editor_empty_layer_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    item = _create_content_and_readback(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        "text",
        tmp_path,
    )
    _open_layers_panel(authed_page)
    lock_button = _layer_lock_button(authed_page, "Текст 1")
    lock_button.click(trial=True)
    lock_button.click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: any(
            int(candidate.get("id", -1)) == int(item["id"])
            and candidate.get("isLock") is True
            for candidate in payload.get("slides", [{}])[0].get("items", [])
        ),
        description="text: isLock=true сохранён перед проверкой layer-row selection",
    )
    assert _visible_selection_tool_count(authed_page) == 0
    _clear_selection_on_board(authed_page)
    _layer_row(authed_page, "Текст 1").click()
    _wait_visible_selection_count(authed_page, 0)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Locked and hidden rows are excluded from every panel selection path")
@pytest.mark.parametrize("unselectable_state", ["locked", "hidden"])
def test_unselectable_layer_is_excluded_from_panel_multi_selection(
    authed_page: Page,
    ui_base_url,
    editor_three_text_layers_presentation,
    api_client,
    auth_token,
    unselectable_state: str,
):
    presentation_id, (first_id, middle_id, _) = editor_three_text_layers_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    first_item = _board_item(authed_page, first_id)
    expect(first_item).to_be_visible(timeout=10_000)
    first_item.click(trial=True)
    first_item.click()
    _open_layers_panel(authed_page)

    middle_row = _layer_row(authed_page, "Текст 2")
    middle_row.click()
    _wait_visible_selection_count(authed_page, 1)

    if unselectable_state == "locked":
        _layer_lock_button(authed_page, "Текст 2").click()
        persisted_key = "isLock"
    else:
        _layer_visibility_button(authed_page, "Текст 2").click()
        persisted_key = "isHidden"

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            (_persisted_item(payload, middle_id) or {}).get(persisted_key) is True
        ),
        description=f"middle layer persisted as {unselectable_state}",
    )
    _wait_visible_selection_count(authed_page, 0)

    middle_row.click()
    _wait_visible_selection_count(authed_page, 0)

    _layer_row(authed_page, "Текст 1").click()
    middle_row.click(modifiers=["ControlOrMeta"])
    _wait_visible_selection_count(authed_page, 1)
    expect(
        authed_page.locator('[role="button"][class*="layerRowSelected"]')
    ).to_have_count(1, timeout=10_000)

    _clear_selection_on_board(authed_page)
    _layer_row(authed_page, "Текст 1").click()
    _layer_row(authed_page, "Текст 3").click(modifiers=["Shift"])
    expect(
        authed_page.locator('[role="button"][class*="layerRowSelected"]')
    ).to_have_count(2, timeout=10_000)
    expect(middle_row).not_to_have_class(re.compile("layerRowSelected"))
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Layer order follows persisted zIndex and context reorder")
def test_layer_order_matches_zindex_and_context_reorder_persists(
    authed_page: Page,
    ui_base_url,
    editor_two_text_layers_presentation,
    api_client,
    auth_token,
):
    presentation_id, (lower_id, upper_id) = editor_two_text_layers_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    lower = _board_item(authed_page, lower_id)
    expect(lower).to_be_visible(timeout=10_000)
    lower.click(trial=True)
    lower.click()
    _open_layers_panel(authed_page)
    assert _two_text_title_order(authed_page) == ["Текст 2", "Текст 1"]

    _layer_context_action(authed_page, "Текст 1", "Самый верх")
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            (lower_item := _persisted_item(payload, lower_id)) is not None
            and (upper_item := _persisted_item(payload, upper_id)) is not None
            and int(lower_item.get("zIndex", -1)) > int(upper_item.get("zIndex", -1))
        ),
        description="нижний текстовый слой перемещён на самый верх",
    )
    assert _persisted_item(persisted, lower_id)["zIndex"] > _persisted_item(
        persisted, upper_id
    )["zIndex"]
    assert _two_text_title_order(authed_page) == ["Текст 1", "Текст 2"]

    authed_page.reload(wait_until="domcontentloaded")
    upper = _board_item(authed_page, upper_id)
    expect(upper).to_be_visible(timeout=10_000)
    upper.click(trial=True)
    upper.click()
    _open_layers_panel(authed_page)
    assert _two_text_title_order(authed_page) == ["Текст 1", "Текст 2"]
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Dragging a layer changes zIndex and survives reload")
def test_layer_drag_and_drop_reorder_persists(
    authed_page: Page,
    ui_base_url,
    editor_two_text_layers_presentation,
    api_client,
    auth_token,
):
    presentation_id, (lower_id, upper_id) = editor_two_text_layers_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    lower = _board_item(authed_page, lower_id)
    expect(lower).to_be_visible(timeout=10_000)
    lower.click(trial=True)
    lower.click()
    _open_layers_panel(authed_page)
    assert _two_text_title_order(authed_page) == ["Текст 2", "Текст 1"]

    handle_box = _layer_drag_handle(authed_page, "Текст 1").bounding_box()
    target_box = _layer_row(authed_page, "Текст 2").bounding_box()
    assert handle_box and target_box, "Не удалось получить геометрию DnD строк слоёв"
    authed_page.mouse.move(
        handle_box["x"] + handle_box["width"] / 2,
        handle_box["y"] + handle_box["height"] / 2,
    )
    authed_page.mouse.down()
    authed_page.mouse.move(
        target_box["x"] + target_box["width"] / 2,
        target_box["y"] + target_box["height"] / 2,
        steps=16,
    )
    authed_page.mouse.up()

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            int((_persisted_item(payload, lower_id) or {}).get("zIndex", -1))
            > int((_persisted_item(payload, upper_id) or {}).get("zIndex", -1))
        ),
        description="DnD переместил Текст 1 над Текст 2",
    )
    assert _two_text_title_order(authed_page) == ["Текст 1", "Текст 2"]

    authed_page.reload(wait_until="domcontentloaded")
    upper = _board_item(authed_page, upper_id)
    expect(upper).to_be_visible(timeout=10_000)
    upper.click(trial=True)
    upper.click()
    _open_layers_panel(authed_page)
    assert _two_text_title_order(authed_page) == ["Текст 1", "Текст 2"]
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Global controls recursively hide and lock all layers")
def test_global_layer_controls_hide_and_lock_all_items(
    authed_page: Page,
    ui_base_url,
    editor_two_text_layers_presentation,
    api_client,
    auth_token,
):
    presentation_id, item_ids = editor_two_text_layers_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    first_item = _board_item(authed_page, item_ids[0])
    expect(first_item).to_be_visible(timeout=10_000)
    first_item.click(trial=True)
    first_item.click()
    _open_layers_panel(authed_page)

    _global_layer_button(authed_page, "visibility").click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: all(
            item.get("isHidden") is True
            for item in payload.get("slides", [{}])[0].get("items", [])
        ),
        description="глобальное скрытие применено ко всем слоям",
    )
    for item_id in item_ids:
        expect(_board_item(authed_page, item_id)).to_be_hidden(timeout=10_000)

    _global_layer_button(authed_page, "visibility").click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: all(
            item.get("isHidden") is not True
            for item in payload.get("slides", [{}])[0].get("items", [])
        ),
        description="глобальное открытие вернуло все слои",
    )
    for item_id in item_ids:
        expect(_board_item(authed_page, item_id)).to_be_visible(timeout=10_000)

    _layer_row(authed_page, "Текст 1").click()
    _wait_visible_selection_count(authed_page, 1)
    _global_layer_button(authed_page, "lock").click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: all(
            item.get("isLock") is True
            for item in payload.get("slides", [{}])[0].get("items", [])
        ),
        description="глобальная блокировка применена ко всем слоям",
    )
    _wait_visible_selection_count(authed_page, 0)
    assert _visible_selection_tool_count(authed_page) == 0
    _clear_selection_on_board(authed_page)
    authed_page.keyboard.press("ControlOrMeta+A")
    _wait_visible_selection_count(authed_page, 0)

    _global_layer_button(authed_page, "lock").click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: all(
            item.get("isLock") is not True
            for item in payload.get("slides", [{}])[0].get("items", [])
        ),
        description="глобальная разблокировка вернула все слои",
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Deleted layer numbers are not reused")
def test_deleted_layer_number_is_not_reused(
    authed_page: Page,
    ui_base_url,
    editor_empty_layer_presentation,
    api_client,
    auth_token,
    tmp_path,
):
    presentation_id = editor_empty_layer_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    first = _create_content_and_readback(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        "text",
        tmp_path,
    )
    first_id = int(first["id"])
    authed_page.keyboard.insert_text("T27898 first numbered layer")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: "T27898 first numbered layer"
        in str((_persisted_item(payload, first_id) or {}).get("value", "")),
        description="первый текстовый слой завершён и сохранён",
    )
    authed_page.locator('#editorLayer #board[data-cur-board="current"]').click(
        position={"x": 8, "y": 8}
    )
    first_board_item = _board_item(authed_page, first_id)
    first_board_item.click(trial=True)
    first_board_item.click()
    _open_layers_panel(authed_page)
    _layer_row(authed_page, "Текст 1").click()
    _wait_visible_selection_count(authed_page, 1)
    authed_page.keyboard.press("Delete")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _persisted_item(payload, first_id) is None,
        description="первый текстовый слой удалён",
    )

    second = _create_content_and_readback(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        "text",
        tmp_path,
    )
    second_id = int(second["id"])
    authed_page.keyboard.insert_text("T27898 second numbered layer")
    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: "T27898 second numbered layer"
        in str((_persisted_item(payload, second_id) or {}).get("value", "")),
        description="второй текстовый слой завершён и сохранён",
    )
    assert int((_persisted_item(saved, second_id) or {})["layerNumber"]) == 2
    authed_page.locator('#editorLayer #board[data-cur-board="current"]').click(
        position={"x": 8, "y": 8}
    )
    second_board_item = _board_item(authed_page, second_id)
    second_board_item.click(trial=True)
    second_board_item.click()
    _open_layers_panel(authed_page)
    expect(_layer_title(authed_page, "Текст 2")).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Custom layer name obeys 0/50/51 character boundaries")
def test_layer_custom_name_boundary_and_fallback_persist(
    authed_page: Page,
    ui_base_url,
    editor_two_text_layers_presentation,
    api_client,
    auth_token,
):
    presentation_id, (item_id, _) = editor_two_text_layers_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    item = _board_item(authed_page, item_id)
    expect(item).to_be_visible(timeout=10_000)
    item.click(trial=True)
    item.click()
    _open_layers_panel(authed_page)

    fifty_chars = "С" * 50
    _layer_title(authed_page, "Текст 1").dblclick()
    name_input = _layer_name_input(authed_page)
    name_input.fill(fifty_chars)
    name_input.press("Enter")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, item_id) or {}).get("customLayerName") == fifty_chars,
        description="имя слоя длиной 50 символов сохранено без потери",
    )
    expect(_layer_title(authed_page, fifty_chars)).to_be_visible(timeout=10_000)

    fifty_one_chars = "Д" * 51
    _layer_title(authed_page, fifty_chars).dblclick()
    name_input = _layer_name_input(authed_page)
    name_input.fill(fifty_one_chars)
    assert name_input.input_value() == fifty_one_chars[:50]
    name_input.press("Enter")
    truncated = fifty_one_chars[:50]
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, item_id) or {}).get("customLayerName") == truncated,
        description="имя длиной 51 символ ограничено до 50",
    )

    _layer_title(authed_page, truncated).dblclick()
    name_input = _layer_name_input(authed_page)
    name_input.fill("   ")
    name_input.press("Enter")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: not (_persisted_item(payload, item_id) or {}).get("customLayerName"),
        description="пробельное имя сброшено к системному",
    )
    expect(_layer_title(authed_page, "Текст 1")).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Group lifecycle preserves children and state transitions")
def test_group_layers_hide_lock_and_ungroup_preserve_children(
    authed_page: Page,
    ui_base_url,
    editor_empty_layer_presentation,
    api_client,
    auth_token,
    tmp_path,
):
    presentation_id = editor_empty_layer_presentation
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    first_shape = _create_content_and_readback(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        "shape",
        tmp_path,
    )
    first_id = int(first_shape["id"])
    _create_content(authed_page, "shape", tmp_path)
    _create_content(authed_page, "shape", tmp_path)
    three_shapes_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: len(
            [
                item
                for item in payload.get("slides", [{}])[0].get("items", [])
                if _is_created_type(item, "shape")
            ]
        )
        == 3,
        description="три фигуры сохранены перед группировкой двух положительных id",
    )
    shapes = [
        item
        for item in three_shapes_payload["slides"][0]["items"]
        if _is_created_type(item, "shape")
    ]
    unrelated_id = first_id
    group_targets = sorted(
        (item for item in shapes if int(item["id"]) != unrelated_id),
        key=lambda item: int(item["layerNumber"]),
    )
    first_shape, second_shape = group_targets
    first_id = int(first_shape["id"])
    second_id = int(second_shape["id"])
    first_layer_name = f"Квадрат {int(first_shape['layerNumber'])}"
    second_layer_name = f"Квадрат {int(second_shape['layerNumber'])}"
    authed_page.reload(wait_until="domcontentloaded")
    expect(_board_item(authed_page, first_id)).to_be_visible(timeout=10_000)
    expect(_board_item(authed_page, second_id)).to_be_visible(timeout=10_000)
    _board_item(authed_page, second_id).click(trial=True)
    _board_item(authed_page, second_id).click()
    _open_layers_panel(authed_page)
    _layer_row(authed_page, first_layer_name).click()
    _layer_row(authed_page, second_layer_name).click(modifiers=["Meta"])
    expect(
        authed_page.locator('[role="button"][class*="layerRowSelected"]')
    ).to_have_count(2, timeout=10_000)
    _layer_row(authed_page, second_layer_name).click(button="right")
    layer_actions = authed_page.locator(".sideMenuHandler").filter(has_text="Слои")
    expect(layer_actions).to_have_count(1, timeout=10_000)
    layer_actions.hover()
    expect(authed_page.get_by_text("Заблокировать", exact=True)).to_have_count(
        1, timeout=10_000
    )
    expect(authed_page.get_by_text("Разблокировать", exact=True)).to_have_count(
        0, timeout=10_000
    )
    authed_page.keyboard.press("Escape")

    _layer_context_action(authed_page, second_layer_name, "Заблокировать")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: all(
            (_persisted_item(payload, item_id) or {}).get("isLock") is True
            for item_id in (first_id, second_id)
        ),
        description="массовая блокировка сохранена для обеих фигур",
    )
    _wait_visible_selection_count(authed_page, 0)
    _layer_row(authed_page, first_layer_name).click()
    _layer_row(authed_page, second_layer_name).click(modifiers=["ControlOrMeta"])
    _wait_visible_selection_count(authed_page, 0)
    _layer_row(authed_page, second_layer_name).click(button="right")
    layer_actions = authed_page.locator(".sideMenuHandler").filter(has_text="Слои")
    expect(layer_actions).to_have_count(1, timeout=10_000)
    layer_actions.hover()
    expect(authed_page.get_by_text("Разблокировать", exact=True)).to_have_count(
        1, timeout=10_000
    )
    expect(authed_page.get_by_text("Заблокировать", exact=True)).to_have_count(
        0, timeout=10_000
    )
    unlock_second = authed_page.get_by_text("Разблокировать", exact=True)
    unlock_second.click(trial=True)
    unlock_second.click()
    _layer_context_action(authed_page, first_layer_name, "Разблокировать")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: all(
            (_persisted_item(payload, item_id) or {}).get("isLock") is not True
            for item_id in (first_id, second_id)
        ),
        description="массовая разблокировка сохранена для обеих фигур",
    )

    _layer_row(authed_page, first_layer_name).click()
    _layer_row(authed_page, second_layer_name).click(modifiers=["Meta"])
    group_button = _group_selection_toolbar_button(authed_page)
    group_button.click(trial=True)
    group_button.click()

    grouped_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: any(
            item.get("type") == "msoGroup"
            and len(item.get("shape_container", [])) == 2
            for item in payload.get("slides", [{}])[0].get("items", [])
        ),
        description="две фигуры объединены в msoGroup через object toolbar",
    )
    group = next(
        item
        for item in grouped_payload["slides"][0]["items"]
        if item.get("type") == "msoGroup"
    )
    group_id = int(group["id"])
    assert {int(item["id"]) for item in group["shape_container"]} == {
        first_id,
        second_id,
    }
    assert any(
        int(item["id"]) == unrelated_id
        for item in grouped_payload["slides"][0]["items"]
    )

    group_board_item = _board_item(authed_page, group_id)
    expect(group_board_item).to_be_visible(timeout=10_000)
    visible_titles = _visible_layer_titles(authed_page)
    assert first_layer_name in visible_titles, visible_titles
    assert second_layer_name in visible_titles, visible_titles
    expect(_layer_title(authed_page, "Группа 1")).to_be_visible(timeout=10_000)
    expect(_layer_title(authed_page, first_layer_name)).to_be_visible(timeout=10_000)
    expect(_layer_title(authed_page, second_layer_name)).to_be_visible(timeout=10_000)

    group_row = _layer_row(authed_page, "Группа 1")
    group_row.click()
    expect(
        authed_page.locator('[role="button"][class*="layerRowSelected"]')
    ).to_have_count(1, timeout=10_000)
    group_row.click(button="right")
    expect(
        authed_page.locator(".sideMenuHandler").filter(has_text="Слои")
    ).to_have_count(1, timeout=10_000)
    for action in ("Скрыть", "Заблокировать"):
        expect(authed_page.get_by_text(action, exact=True)).to_have_count(
            1, timeout=10_000
        )
    hide_group = authed_page.get_by_text("Скрыть", exact=True)
    hide_group.click(trial=True)
    hide_group.click()

    group_item = _board_item(authed_page, group_id)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, group_id) or {}).get("isHidden")
        is True,
        description="скрытие группы сохранено на контейнере",
    )
    expect(group_item).to_be_hidden(timeout=10_000)
    _layer_visibility_button(authed_page, "Группа 1").click()
    expect(group_item).to_be_visible(timeout=10_000)

    _layer_row(authed_page, "Группа 1").click()
    _wait_visible_selection_count(authed_page, 1)
    assert _visible_selection_tool_count(authed_page) > 0
    _layer_lock_button(authed_page, "Группа 1").click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, group_id) or {}).get("isLock")
        is True,
        description="блокировка группы сохранена",
    )
    assert _visible_selection_tool_count(authed_page) == 0
    _clear_selection_on_board(authed_page)
    authed_page.keyboard.press("Meta+A")
    _wait_visible_selection_count(authed_page, 1)
    _layer_lock_button(authed_page, "Группа 1").click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, group_id) or {}).get("isLock")
        is not True,
        description="группа разблокирована перед разгруппировкой",
    )

    _layer_row(authed_page, "Группа 1").click()
    expect(
        authed_page.locator('[role="button"][class*="layerRowSelected"]')
    ).to_have_count(1, timeout=10_000)
    authed_page.keyboard.press("ControlOrMeta+Shift+G")
    ungrouped_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            not any(
                item.get("type") == "msoGroup"
                for item in payload.get("slides", [{}])[0].get("items", [])
            )
            and len(payload.get("slides", [{}])[0].get("items", [])) == 3
        ),
        description="группа разобрана обратно без изменения контрольной фигуры",
    )
    assert len(ungrouped_payload["slides"][0]["items"]) == 3
    assert all(
        item.get("type") == "shape"
        for item in ungrouped_payload["slides"][0]["items"]
    )
    assert all(
        item.get("parentId") in (None, 0)
        for item in ungrouped_payload["slides"][0]["items"]
    )
    expect(_layer_title(authed_page, first_layer_name)).to_be_visible(timeout=10_000)
    expect(_layer_title(authed_page, second_layer_name)).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Duplicated slide layer states are independent")
def test_duplicated_slide_layers_have_independent_hide_and_lock_state(
    authed_page: Page,
    ui_base_url,
    editor_duplicate_layer_presentation,
    api_client,
    auth_token,
):
    presentation_id, original_item_id = editor_duplicate_layer_presentation
    layer_name = "T27898 independent layer"
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    original_item = _board_item(authed_page, original_item_id)
    expect(original_item).to_be_visible(timeout=10_000)
    original_item.click(trial=True)
    original_item.click()

    _duplicate_slide_via_context_menu(authed_page, 1, 1)
    duplicated = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: len(payload.get("slides", [])) == 2,
        description="слайд с одним именованным слоем продублирован",
    )
    slides = sorted(duplicated["slides"], key=lambda slide: int(slide["order"]))
    duplicate_slide = slides[1]
    duplicate_slide_id = int(duplicate_slide["id"])
    duplicate_item = next(
        item
        for item in duplicate_slide["items"]
        if item.get("customLayerName") == layer_name
    )
    duplicate_item_id = int(duplicate_item["id"])
    assert duplicate_item_id != original_item_id

    _activate_slide(authed_page, 1, 1)
    original_item = _board_item(authed_page, original_item_id)
    expect(original_item).to_be_visible(timeout=10_000)
    original_item.click(trial=True)
    original_item.click()
    _open_layers_panel(authed_page)
    _layer_visibility_button(authed_page, layer_name).click()
    hidden_original = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            (_persisted_item(payload, original_item_id) or {}).get("isHidden")
            is True
            and (_persisted_item(payload, duplicate_item_id) or {}).get("isHidden")
            is not True
        ),
        description="скрытие original не изменило clone",
    )
    assert (_persisted_item(hidden_original, duplicate_item_id) or {}).get(
        "isHidden"
    ) is not True

    _activate_slide(authed_page, duplicate_slide_id, 2)
    duplicate_board_item = _board_item(authed_page, duplicate_item_id)
    expect(duplicate_board_item).to_be_visible(timeout=10_000)
    duplicate_board_item.click(trial=True)
    duplicate_board_item.click()
    _open_layers_panel(authed_page)
    _layer_lock_button(authed_page, layer_name).click()
    independent = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            (_persisted_item(payload, original_item_id) or {}).get("isLock")
            is not True
            and (_persisted_item(payload, duplicate_item_id) or {}).get("isLock")
            is True
        ),
        description="блокировка clone не изменила original",
    )
    assert (_persisted_item(independent, original_item_id) or {}).get("isHidden") is True
    assert (_persisted_item(independent, duplicate_item_id) or {}).get("isHidden") is not True
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Extended media layers hide and show atomically")
@pytest.mark.parametrize(
    ("item_type", "layer_name"),
    [pytest.param(item_type, layer_name, id=item_type) for item_type, layer_name in EXTENDED_LAYER_TYPES],
)
def test_extended_media_layer_visibility_transition(
    authed_page: Page,
    ui_base_url,
    editor_extended_layers_presentation,
    api_client,
    auth_token,
    item_type: str,
    layer_name: str,
):
    presentation_id, inventory = editor_extended_layers_presentation
    slide_id, item_id = inventory[item_type]
    authed_page.route(
        "**/static/cloud/3dmodels/t27898-empty-model/scene.gltf",
        lambda route: route.fulfill(
            status=200,
            content_type="model/gltf+json",
            body='{"asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[]}],"nodes":[]}',
        ),
    )
    authed_page.route(
        f"{SKETCHFAB_ORIGIN}/**",
        lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body="<html><body>T27898 isolated Sketchfab fixture</body></html>",
        ),
    )
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    _activate_slide(authed_page, slide_id, slide_id)
    board_item = _board_item(authed_page, item_id)
    expect(board_item).to_be_visible(timeout=10_000)
    board_item.click(position={"x": 6, "y": 6}, trial=True)
    board_item.click(position={"x": 6, "y": 6})
    _open_layers_panel(authed_page)
    expect(_layer_title(authed_page, layer_name)).to_be_visible(timeout=10_000)

    _layer_visibility_button(authed_page, layer_name).click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, item_id) or {}).get("isHidden")
        is True,
        description=f"{item_type}: isHidden=true сохранён",
    )
    expect(board_item).to_be_hidden(timeout=10_000)
    _layer_visibility_button(authed_page, layer_name).click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, item_id) or {}).get("isHidden")
        is not True,
        description=f"{item_type}: слой снова видим",
    )
    expect(board_item).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Extended media layers lock independently from visibility")
@pytest.mark.parametrize(
    ("item_type", "layer_name"),
    [pytest.param(item_type, layer_name, id=item_type) for item_type, layer_name in EXTENDED_LAYER_TYPES],
)
def test_extended_media_layer_lock_transition(
    authed_page: Page,
    ui_base_url,
    editor_extended_layers_presentation,
    api_client,
    auth_token,
    item_type: str,
    layer_name: str,
):
    presentation_id, inventory = editor_extended_layers_presentation
    slide_id, item_id = inventory[item_type]
    authed_page.route(
        "**/static/cloud/3dmodels/t27898-empty-model/scene.gltf",
        lambda route: route.fulfill(
            status=200,
            content_type="model/gltf+json",
            body='{"asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[]}],"nodes":[]}',
        ),
    )
    authed_page.route(
        f"{SKETCHFAB_ORIGIN}/**",
        lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body="<html><body>T27898 isolated Sketchfab fixture</body></html>",
        ),
    )
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    _activate_slide(authed_page, slide_id, slide_id)
    board_item = _board_item(authed_page, item_id)
    expect(board_item).to_be_visible(timeout=10_000)
    board_item.click(position={"x": 6, "y": 6}, trial=True)
    board_item.click(position={"x": 6, "y": 6})
    _open_layers_panel(authed_page)

    _layer_lock_button(authed_page, layer_name).click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (_persisted_item(payload, item_id) or {}).get("isLock") is True,
        description=f"{item_type}: isLock=true сохранён",
    )
    assert _visible_selection_tool_count(authed_page) == 0
    _clear_selection_on_board(authed_page)
    authed_page.keyboard.press("ControlOrMeta+A")
    _wait_visible_selection_count(authed_page, 1)

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, slide_id, slide_id)
    board_item = _board_item(authed_page, item_id)
    expect(board_item).to_be_visible(timeout=10_000)
    bounds = board_item.bounding_box()
    assert bounds is not None, f"{item_type}: объект не имеет geometry после reload"
    authed_page.mouse.click(bounds["x"] + 6, bounds["y"] + 6)
    _wait_visible_selection_count(authed_page, 0)
    assert _visible_selection_tool_count(authed_page) == 0
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor layers")
@allure.story("Non-groupable item types disable group action for selection")
@pytest.mark.parametrize(
    ("editor_non_groupable_pair_presentation", "restricted_type", "layer_name"),
    [
        pytest.param("table", "table", "Таблица 1", id="table"),
        pytest.param("chart", "chart", "Диаграмма 1", id="chart"),
        pytest.param("model3d", "model3d", "3D объект 1", id="model3d"),
    ],
    indirect=["editor_non_groupable_pair_presentation"],
)
def test_non_groupable_layer_type_suppresses_group_action(
    authed_page: Page,
    ui_base_url,
    editor_non_groupable_pair_presentation,
    restricted_type: str,
    layer_name: str,
):
    presentation_id, (text_id, _) = editor_non_groupable_pair_presentation
    authed_page.route(
        "**/static/cloud/3dmodels/t27898-empty-model/scene.gltf",
        lambda route: route.fulfill(
            status=200,
            content_type="model/gltf+json",
            body='{"asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[]}],"nodes":[]}',
        ),
    )
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    text_item = _board_item(authed_page, text_id)
    expect(text_item).to_be_visible(timeout=10_000)
    text_item.click(trial=True)
    text_item.click()
    _open_layers_panel(authed_page)
    _layer_row(authed_page, "Текст 1").click()
    _layer_row(authed_page, layer_name).click(modifiers=["Meta"])
    expect(
        authed_page.locator('[role="button"][class*="layerRowSelected"]')
    ).to_have_count(2, timeout=10_000)
    _layer_row(authed_page, layer_name).click(button="right")
    expect(authed_page.get_by_text("Скрыть", exact=True)).to_have_count(
        1, timeout=10_000
    )
    assert authed_page.get_by_text("Группировать", exact=True).count() == 0, (
        f"{restricted_type}: запрещённая пара получила действие Группировать"
    )
    authed_page.keyboard.press("Escape")
    assert_editor_health(authed_page, failures, console)
