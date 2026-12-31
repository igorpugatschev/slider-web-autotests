"""P0 olddev coverage for the current Editor release candidate.

The scenarios are derived from the accepted test basis for tasks 27788, 27846
and 27832. They use disposable presentations and persisted JSON as the business
oracle, so an unsaved MobX-only UI state cannot pass the test.
"""

from __future__ import annotations

import json
import math
import re
import zipfile
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.conftest import (
    PRIMARY_ACCOUNT,
    SECOND_ACCOUNT,
    build_role_auth_storage_state,
)
from tests.ui.editor_content_helpers import (
    assert_editor_health,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from utils.test_layer_contracts import ExpectedStageDefect


SHAPE_ID = 2001
SHAPE_IDS = (SHAPE_ID, SHAPE_ID + 1, SHAPE_ID + 2)
LOCKED_SELECTION_SHAPE_ID = 4001
HIDDEN_SELECTION_SHAPE_ID = LOCKED_SELECTION_SHAPE_ID + 1
SELECTION_RESERVED_MAX_ID = HIDDEN_SELECTION_SHAPE_ID + 1
SELECTION_PADDING_PX = 10
MINIMAL_SLIDE_TEMPLATE = {
    "id": 0,
    "items": [],
    "image": None,
    "backgroundColor": None,
    "bgMode": "color",
    "bgImage": None,
    "gradientStart": "accent1",
    "gradientEnd": "accent2",
    "gradientAngle": "45",
    "width": 1920,
    "height": 1080,
}


class EditorZeroCoordinateFitStageDefect(ExpectedStageDefect):
    """Editor does not apply the accepted vertical fit offset to top=0."""


class EditorDefaultNumerationTypographyStageDefect(ExpectedStageDefect):
    """Default numeration is rendered as 20 px instead of the required 10 px."""


class EditorNumerationMarqueeStageDefect(ExpectedStageDefect):
    """Marquee includes numeration that is reserved for individual selection."""


class EditorTitleOnlyNumerationDuplicateStageDefect(ExpectedStageDefect):
    """A duplicated title slide leaks its title-only numeration into a content slide."""


class EditorBrandingVisibilityScopeStageDefect(ExpectedStageDefect):
    """Hiding global branding from one slide hides it on every slide."""


def _shape_item(*, item_id: int, slide_id: int, top: float, left: float) -> dict:
    return {
        "id": item_id,
        "type": "shape",
        "slideId": slide_id,
        "shapeType": "square",
        "value": "",
        "top": top,
        "left": left,
        "width": 320,
        "height": 180,
        "angle": 0,
        "transform": "rotate(0deg)",
        "opacity": 1,
        "backgroundColorOpacity": 1,
        "zIndex": 1,
        "backgroundColor": "accent1",
        "fontSize": 24,
        "fontWeight": "400",
        "fontFamily": "Montserrat",
        "color": "text",
        "textAlign": "center",
        "lineHeight": 1.2,
        "letterSpacing": 0,
        "verticalAlign": "middle",
        "stroke": {"color": "accent2", "width": 8, "opacity": 1},
        "resize": {"sides": "all", "type": "ordinary"},
        "shadow": {"type": "none", "value": "unset", "opacity": 0.2},
        "options": ["backgroundColor", "border", "opacity", "shadow", "borderRadius"],
        "newItem": False,
        "isEditable": False,
        "offset": {},
        "parentId": None,
        "groupId": None,
        "radius": 0,
        "borderGradient": {
            "angle": 180,
            "endColor": "accent2",
            "endColorOpacity": 1,
            "isGradient": False,
            "startColor": "accent2",
            "startColorOpacity": 1,
        },
        "gradient": {
            "angle": 180,
            "endColor": "accent1",
            "endColorOpacity": 1,
            "isGradient": False,
            "startColor": "accent1",
            "startColorOpacity": 1,
        },
    }


def _slide(
    slide_id: int,
    order: int,
    *,
    shape_id: int,
    shape_top: float,
    shape_left: float,
) -> dict:
    items = [
        _shape_item(
            item_id=shape_id,
            slide_id=slide_id,
            top=shape_top,
            left=shape_left,
        )
    ]
    return {
        "id": slide_id,
        "order": order,
        "items": items,
        "ref": None,
        "itemCount": len(items),
        "maxLayer": 1 if items else 0,
        "isModificated": False,
        "width": 1920,
        "height": 1080,
        "image": None,
        "backgroundColor": None,
        "bgMode": "color",
        "bgImage": None,
        "gradientStart": "accent1",
        "gradientEnd": "accent2",
        "gradientAngle": "45",
        "isGenerating": False,
        "isMorphTransition": True,
        "isVisible": True,
        "isActive": order == 1,
        "isSelected": order == 1,
        "imageQuality": "sd",
    }


def _release_candidate_presentation_json(
    *,
    first_shape_top: float = 40,
    first_shape_left: float = 40,
) -> dict:
    return {
        "title": "Editor release candidate QA",
        "device": "qa",
        "mail": "qa",
        "colors": {
            "background": "#FFFFFF",
            "text": "#0D0D0D",
            "accent1": "#E3F261",
            "accent2": "#005BFF",
            "transparent": "transparent",
        },
        "fonts": {
            "title": {"color": "text", "fontFamily": "Montserrat", "fontSize": 96, "fontWeight": "700"},
            "main": {"color": "text", "fontFamily": "Montserrat", "fontSize": 24, "fontWeight": "400"},
            "list": {"color": "text", "fontFamily": "Montserrat", "fontSize": 24, "fontWeight": "400"},
            "list_bullet": {"color": "text", "fontFamily": "Montserrat", "fontSize": 24, "fontWeight": "400"},
            "list_number": {"color": "text", "fontFamily": "Montserrat", "fontSize": 24, "fontWeight": "400"},
        },
        "slides": [
            _slide(
                1,
                1,
                shape_id=SHAPE_IDS[0],
                shape_top=first_shape_top,
                shape_left=first_shape_left,
            ),
            _slide(2, 2, shape_id=SHAPE_IDS[1], shape_top=10, shape_left=10),
            _slide(3, 3, shape_id=SHAPE_IDS[2], shape_top=100, shape_left=100),
        ],
        "maxId": SHAPE_IDS[-1],
        "slideMaxId": 3,
        "groupedItems": {},
        "scale": 0.44,
        "isTemplate": False,
        "templateList": json.dumps([MINIMAL_SLIDE_TEMPLATE]),
    }


@pytest.fixture(scope="function")
def editor_release_candidate_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    set_presentation_json(
        api_client,
        auth_token,
        presentation_id,
        _release_candidate_presentation_json(),
    )
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


@pytest.fixture(scope="function")
def editor_branding_visibility_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    set_presentation_json(
        api_client,
        auth_token,
        presentation_id,
        _release_candidate_presentation_json(),
    )
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _numeration_selection_presentation_json() -> dict:
    payload = _release_candidate_presentation_json()
    second_slide = next(slide for slide in payload["slides"] if slide["id"] == 2)
    selectable_shape = second_slide["items"][0]
    selectable_shape.update({"top": 420, "left": 1280, "width": 260, "height": 160})
    locked_shape = _shape_item(
        item_id=LOCKED_SELECTION_SHAPE_ID,
        slide_id=2,
        top=80,
        left=80,
    )
    locked_shape.update(
        {
            "isLock": True,
            "zIndex": 2,
            "backgroundColor": "accent2",
        }
    )
    hidden_shape = _shape_item(
        item_id=HIDDEN_SELECTION_SHAPE_ID,
        slide_id=2,
        top=80,
        left=520,
    )
    hidden_shape.update(
        {
            "isHidden": True,
            "zIndex": 3,
            "backgroundColor": "accent1",
        }
    )
    second_slide["items"].extend([locked_shape, hidden_shape])
    second_slide["itemCount"] = len(second_slide["items"])
    second_slide["maxLayer"] = 3
    payload["maxId"] = SELECTION_RESERVED_MAX_ID
    return payload


@pytest.fixture(scope="function")
def editor_numeration_selection_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    set_presentation_json(
        api_client,
        auth_token,
        presentation_id,
        _numeration_selection_presentation_json(),
    )
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_release_candidate_editor(page: Page, ui_base_url: str, presentation_id: int):
    failures, console = open_editor(
        page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    expect(page.locator(f'#editorLayer #item_parent[data-id="{SHAPE_ID}"]')).to_be_visible(timeout=10_000)
    return failures, console


def _find_item(payload: dict, item_id: int = SHAPE_ID) -> dict | None:
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if int(item.get("id", -1)) == item_id:
                return item
    return None


def _find_slide_entry(payload: dict, slide_id: int, item_id: int) -> dict | None:
    for slide in payload.get("slides", []):
        if int(slide.get("id", -1)) != slide_id:
            continue
        for item in slide.get("items", []):
            if int(item.get("id", -1)) == item_id:
                return item
    return None


def _find_branding_numeration(
    payload: dict,
    *,
    scope: str | None = None,
    slide_id: int | None = None,
) -> dict | None:
    items = payload.get("items", {})
    item_values = items.values() if isinstance(items, dict) else items
    for item in item_values:
        if (
            item.get("type") == "branding"
            and item.get("brandingSubtype") == "numeration"
            and (scope is None or item.get("brandingScope") == scope)
            and (slide_id is None or int(item.get("slideId", -1)) == slide_id)
        ):
            return item
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if (
                item.get("type") == "branding"
                and item.get("brandingSubtype") == "numeration"
                and (scope is None or item.get("brandingScope") == scope)
                and (slide_id is None or int(item.get("slideId", -1)) == slide_id)
            ):
                return item
    return None


def _find_branding_item(
    payload: dict,
    subtype: str,
    *,
    scope: str | None = None,
    slide_id: int | None = None,
) -> dict | None:
    for item in _branding_items(payload, subtype):
        if (
            (scope is None or item.get("brandingScope") == scope)
            and (slide_id is None or int(item.get("slideId", -1)) == slide_id)
        ):
            return item
    return None


def _branding_items(payload: dict, subtype: str) -> list[dict]:
    items = payload.get("items", {})
    item_values = items.values() if isinstance(items, dict) else items
    candidates = list(item_values) + [
        item
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
    ]
    unique: dict[int, dict] = {}
    for item in candidates:
        if (
            item.get("type") == "branding"
            and item.get("brandingSubtype") == subtype
        ):
            unique[int(item["id"])] = item
    return list(unique.values())


def _find_persisted_item(payload: dict, item_id: int) -> dict | None:
    items = payload.get("items", {})
    item_values = items.values() if isinstance(items, dict) else items
    for item in item_values:
        if int(item.get("id", -1)) == item_id:
            return item
    return _find_item(payload, item_id)


def _all_slides_have_size(payload: dict, width: int, height: int) -> bool:
    slides = payload.get("slides", [])
    return len(slides) == 3 and all(
        slide.get("width") == width and slide.get("height") == height
        for slide in slides
    )


def _all_items_have_geometry(
    payload: dict,
    expected_geometry: dict[int, dict[str, float]],
    *,
    tolerance: float = 2.0,
) -> bool:
    for item_id, geometry in expected_geometry.items():
        item = _find_item(payload, item_id)
        if item is None:
            return False
        if any(
            not math.isclose(float(item.get(key, -1)), expected, abs_tol=tolerance)
            for key, expected in geometry.items()
        ):
            return False
    return True


def _activate_slide(page: Page, slide_id: int, order: int) -> None:
    thumbnail = _thumbnail(page, slide_id, order)
    expect(thumbnail).to_have_count(1, timeout=10_000)
    expect(thumbnail).to_be_visible(timeout=10_000)
    thumbnail.click()


def _thumbnail(page: Page, slide_id: int, order: int):
    return page.locator(
        f'#slide-list-container div[data-id="{slide_id}"][data-order="{order}"]'
    )


def _open_branding_numeration(page: Page) -> None:
    branding_button = page.get_by_role("button", name="Брендинг")
    expect(branding_button).to_be_visible(timeout=10_000)
    branding_button.click()
    numeration_tab = page.get_by_role("button", name="Номер слайда")
    expect(numeration_tab).to_be_visible(timeout=10_000)
    numeration_tab.click()
    expect(page.get_by_text("Все слайды", exact=True)).to_be_visible(timeout=10_000)


def _upload_global_logo(page: Page, tmp_path: Path) -> None:
    logo_path = tmp_path / "t27788-branding-visibility.svg"
    svg_namespace = "http" + "://www.w3.org/2000/svg"
    logo_path.write_text(
        f'<svg xmlns="{svg_namespace}" width="80" height="40">'
        '<rect width="80" height="40" fill="#4477CC"/></svg>',
        encoding="utf-8",
    )
    branding_button = page.get_by_role("button", name="Брендинг")
    expect(branding_button).to_be_visible(timeout=10_000)
    branding_button.click()
    file_input = page.locator("#logotype_load_button")
    expect(file_input).to_be_attached(timeout=10_000)
    file_input.set_input_files(str(logo_path))
    expect(page.get_by_role("img", name="Branding logotype")).to_be_visible(
        timeout=20_000
    )
    all_slides = page.get_by_text("Все слайды", exact=True)
    expect(all_slides).to_be_enabled(timeout=10_000)
    all_slides.click()


def _close_branding_numeration(page: Page) -> None:
    close_button = page.locator('[title="Брендинг"]').get_by_role("button")
    close_button.click(trial=True)
    close_button.click()
    expect(page.get_by_text("Все слайды", exact=True)).to_be_hidden(timeout=10_000)


def _enable_global_numeration(page: Page) -> None:
    _enable_numeration_feature(page)
    all_slides = page.get_by_text("Все слайды", exact=True)
    expect(all_slides).to_be_enabled(timeout=10_000)
    all_slides.click()


def _enable_numeration_feature(page: Page) -> None:
    enable_switch = page.get_by_role("switch", name="Показывать номер слайда", exact=True)
    expect(enable_switch).to_be_visible(timeout=10_000)
    if enable_switch.get_attribute("aria-checked") != "true":
        enable_switch.click()
    expect(enable_switch).to_be_checked(timeout=10_000)


def _enable_title_numeration(page: Page) -> None:
    title_switch = page.get_by_role(
        "switch",
        name="Показывать номер слайда на титульном слайде",
        exact=True,
    )
    expect(title_switch).to_be_visible(timeout=10_000)
    if title_switch.get_attribute("aria-checked") != "true":
        title_switch.click()
    expect(title_switch).to_be_checked(timeout=10_000)


def _numeration_settings(payload: dict) -> dict:
    branding = payload.get("branding") or {}
    return branding.get("numeration") or {}


def _plain_numeration_value(item: dict) -> str:
    value = item.get("value", "")
    if isinstance(value, dict):
        text_nodes: list[str] = []

        def collect_text(node) -> None:
            if isinstance(node, dict):
                if isinstance(node.get("text"), str):
                    text_nodes.append(node["text"])
                for child in node.get("content", []):
                    collect_text(child)
            elif isinstance(node, list):
                for child in node:
                    collect_text(child)

        collect_text(value)
        return "".join(text_nodes).strip()
    return re.sub(r"<[^>]*>", "", str(value)).replace("&nbsp;", " ").strip()


def _current_board(page: Page):
    return page.locator('#editorLayer #board[data-cur-board="current"]')


def _board_numeration(page: Page):
    return _current_board(page).locator("[data-branding-numeration]")


def _board_branding(page: Page, subtype: str):
    selector = {
        "logo": "[data-branding-logo]",
        "numeration": "[data-branding-numeration]",
    }[subtype]
    return _current_board(page).locator(selector)


def _numeration_editor(page: Page, item_id: int):
    item = page.locator(
        f'#editorLayer #board[data-cur-board="current"] #item_parent[data-id="{item_id}"]'
    )
    expect(item).to_be_visible(timeout=10_000)
    editor = item.locator("[data-branding-numeration] .ProseMirror")
    expect(editor).to_have_attribute("contenteditable", "true", timeout=10_000)
    return item, editor


def _select_current_slide_numeration(page: Page) -> None:
    enable_switch = page.get_by_role("switch", name="Показывать номер слайда", exact=True)
    if enable_switch.get_attribute("aria-checked") != "true":
        enable_switch.click()
    expect(enable_switch).to_be_checked(timeout=10_000)
    current_slide = page.get_by_text("Текущий слайд", exact=True)
    expect(current_slide).to_be_enabled(timeout=10_000)
    current_slide.click()


def _disable_numeration_switch(page: Page, switch_name: str) -> None:
    switch = page.get_by_role("switch", name=switch_name, exact=True)
    expect(switch).to_be_checked(timeout=10_000)
    switch.click()
    confirm = page.get_by_role("button", name="Удалить", exact=True)
    expect(confirm).to_be_visible(timeout=10_000)
    confirm.click()
    expect(switch).not_to_be_checked(timeout=10_000)


def _add_slide_from_available_template(page: Page) -> None:
    add_slide = page.get_by_test_id("show-templates-btn")
    expect(add_slide).to_be_enabled(timeout=10_000)
    add_slide.click()
    templates = page.locator('[data-testid^="template-item-"]')
    expect(templates).not_to_have_count(0, timeout=10_000)
    template_ids = []
    for template in templates.all():
        test_id = template.get_attribute("data-testid") or ""
        match = re.fullmatch(r"template-item-(\d+)", test_id)
        if match:
            template_ids.append(int(match.group(1)))
    assert template_ids, "Editor не показал ни одного шаблона с публичным data-testid"
    page.get_by_test_id(f"template-item-{min(template_ids)}").click()


def _delete_slide_via_context_menu(page: Page, slide_id: int, order: int) -> None:
    thumbnail = _thumbnail(page, slide_id, order)
    expect(thumbnail).to_have_count(1, timeout=10_000)
    thumbnail.click(button="right")
    delete_slide = page.get_by_text("Удалить слайд", exact=True)
    expect(delete_slide).to_be_visible(timeout=10_000)
    delete_slide.click()


def _duplicate_slide_via_context_menu(page: Page, slide_id: int, order: int) -> None:
    thumbnail = _thumbnail(page, slide_id, order)
    expect(thumbnail).to_have_count(1, timeout=10_000)
    thumbnail.click(button="right")
    duplicate_slide = page.get_by_text("Дублировать", exact=True)
    expect(duplicate_slide).to_be_visible(timeout=10_000)
    duplicate_slide.click()


def _open_layers_panel(page: Page) -> None:
    show_layers = page.get_by_role("option", name="Показать слои")
    layer_menu = page.get_by_role("menuitem", name="Layer menu")
    if layer_menu.count() == 0:
        board = _current_board(page)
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
    expect(show_layers).to_have_count(1)
    show_layers.click(trial=True)
    show_layers.click()
    expect(page.get_by_text("Слои", exact=True)).to_be_visible(timeout=10_000)


def _hide_layer_via_context_menu(page: Page, layer_name: str) -> None:
    title = page.locator(f'span[title="{layer_name}"]')
    expect(title).to_have_count(1, timeout=10_000)
    row = title.locator("..")
    expect(row).to_be_visible(timeout=10_000)
    row.click(button="right")
    hide = page.get_by_text("Скрыть", exact=True)
    expect(hide).to_have_count(1, timeout=10_000)
    hide.click(trial=True)
    hide.click()


def _toggle_layer_visibility(page: Page, layer_name: str) -> None:
    names = [layer_name]
    if layer_name == "Нумерация":
        names.append("Номер слайда")
    title = page.locator(
        ", ".join(f'span[title="{name}"]' for name in names)
    )
    expect(title).to_have_count(1, timeout=30_000)
    row = title.locator("..")
    button = row.locator('[role="button"][class*="visibilityButton"]')
    expect(button).to_have_count(1, timeout=10_000)
    expect(button).to_be_visible(timeout=10_000)
    button.click(trial=True)
    button.click()


def _current_item(page: Page, item_id: int):
    item = _current_board(page).locator(f'#item_parent[data-id="{item_id}"]')
    expect(item).to_have_count(1, timeout=10_000)
    expect(item).to_be_visible(timeout=10_000)
    return item


def _expanded_bounds(bounds: dict[str, float], padding: float) -> dict[str, float]:
    return {
        "x": bounds["x"] - padding,
        "y": bounds["y"] - padding,
        "width": bounds["width"] + 2 * padding,
        "height": bounds["height"] + 2 * padding,
    }


def _assert_bounds_close(
    actual: dict[str, float],
    expected: dict[str, float],
    *,
    tolerance: float = 12,
) -> None:
    actual_edges = (
        actual["x"],
        actual["y"],
        actual["x"] + actual["width"],
        actual["y"] + actual["height"],
    )
    expected_edges = (
        expected["x"],
        expected["y"],
        expected["x"] + expected["width"],
        expected["y"] + expected["height"],
    )
    for actual_value, expected_value in zip(actual_edges, expected_edges, strict=True):
        assert math.isclose(actual_value, expected_value, abs_tol=tolerance), (
            f"selection={actual} expected={expected} tolerance={tolerance}"
        )


def _drag_selection_area_around(page: Page, item_box: dict[str, float]) -> None:
    board_box = _current_board(page).bounding_box()
    assert board_box, "Не удалось измерить board"
    start_x = max(board_box["x"] + 3, item_box["x"] - 18)
    start_y = max(board_box["y"] + 3, item_box["y"] - 18)
    end_x = min(
        board_box["x"] + board_box["width"] - 3,
        item_box["x"] + item_box["width"] + 8,
    )
    end_y = min(
        board_box["y"] + board_box["height"] - 3,
        item_box["y"] + item_box["height"] + 8,
    )
    page.mouse.move(start_x, start_y)
    page.mouse.down()
    page.mouse.move(end_x, end_y, steps=12)
    page.mouse.up()


def _drag_slide_before(
    page: Page,
    *,
    source_id: int,
    source_order: int,
    target_id: int,
    target_order: int,
) -> None:
    source = page.locator(
        f'#slide-list-container div[data-id="{source_id}"][data-order="{source_order}"]'
    )
    target = page.locator(
        f'#slide-list-container div[data-id="{target_id}"][data-order="{target_order}"]'
    )
    expect(source).to_have_count(1, timeout=10_000)
    expect(target).to_have_count(1, timeout=10_000)
    target_box = target.bounding_box()
    assert target_box, "Не удалось измерить целевой thumbnail для drag-and-drop"
    target_position = {"x": target_box["width"] / 2, "y": 2}
    source.drag_to(target, trial=True)
    source.drag_to(target, target_position=target_position, steps=10)


def _open_slide_size_modal(page: Page) -> None:
    page.locator('[data-modal-type="settings"]').click()
    option = page.get_by_text("Размер слайда", exact=True)
    expect(option).to_be_visible(timeout=10_000)
    option.click()
    expect(page.get_by_role("form", name="Slide size settings")).to_be_visible(timeout=10_000)


def _set_custom_slide_size(page: Page, width_cm: str, height_cm: str) -> None:
    form = page.get_by_role("form", name="Slide size settings")
    unlock = form.get_by_role("button", name="Unlock aspect ratio")
    expect(unlock).to_be_visible(timeout=10_000)
    unlock.click()
    dimensions = form.get_by_role("group", name="Slide dimensions in centimeters")
    inputs = dimensions.locator('input[type="text"]')
    expect(inputs).to_have_count(2, timeout=10_000)
    width = inputs.nth(0)
    height = inputs.nth(1)
    width.fill(width_cm)
    height.fill(height_cm)
    height.press("Tab")
    form.get_by_role("button", name="Save slide size").click()


def _set_palette_transparency(
    page: Page,
    bubble_index: int,
    label: str,
    expected_color: str,
    percentage: int,
) -> dict:
    bubble = page.locator(".color_bubble_big").nth(bubble_index)
    expect(bubble).to_be_visible(timeout=10_000)
    bubble_color = bubble.evaluate("element => getComputedStyle(element).backgroundColor")
    assert bubble_color == expected_color, (
        f"Swatch {label} имеет цвет {bubble_color}, ожидался {expected_color}"
    )
    bubble.click()
    panel = page.locator(".pannel_color_container").filter(has_text="Прозрачность")
    expect(panel).to_be_visible(timeout=10_000)
    track = panel.locator(".slider-track")
    box = track.bounding_box()
    assert box, f"Не удалось определить slider прозрачности для {label}"
    start_x = min(20, box["width"] - 1)
    target_x = min(20 + box["width"] * percentage / 100, box["width"] - 1)
    y = box["height"] / 2
    track.hover(position={"x": start_x, "y": y})
    page.mouse.down()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => resolve()))")
    track.hover(position={"x": target_x, "y": y})
    filled = panel.locator(".slider-filled")
    expect(filled).not_to_have_attribute("style", "width: 0%;", timeout=5_000)
    filled_style = filled.get_attribute("style") or ""
    ui_percentage = float(filled_style.split(":", 1)[1].rstrip("%; "))
    assert abs(ui_percentage - percentage) <= 3, (
        f"Slider {label} показал {ui_percentage}%, ожидалось {percentage}%"
    )
    page.mouse.up()
    backlayer = page.locator(".backlayer_pannel_color")
    if backlayer.count() and backlayer.is_visible():
        backlayer.click()
    return {"color": bubble_color, "transparency": ui_percentage}


def _open_selected_item_side_menu(page: Page) -> None:
    settings_button = page.locator('[class*="right_button"]').first
    expect(settings_button).to_be_visible(timeout=10_000)
    settings_button.click()
    expect(page.locator('[title="Прозрачность"]')).to_be_visible(timeout=10_000)


@allure.feature("Editor branding")
@allure.story("EDITOR-SLIDE-NUMERATION-PERSISTENCE-001: global slide numeration is persisted without an unrelated action")
def test_editor_global_numeration_is_saved_immediately(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            (numeration_item := _find_branding_numeration(payload)) is not None
            and numeration_item.get("brandingScope") == "all"
        ),
        description="глобальный branding item нумерации сохранён сразу после включения",
    )
    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    expect(authed_page.locator("#editorLayer #board[data-cur-board='current']").get_by_text("2", exact=True)).to_be_visible(
        timeout=10_000
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-STATE-001/NUM-SCOPE-001: disabled state and current-slide scope are durable")
def test_editor_numeration_off_then_current_scope_has_exact_slide_set(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    initial = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload) is None,
        description="при выключенной нумерации branding item отсутствует",
    )
    assert _find_branding_numeration(initial) is None

    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    enable_switch = authed_page.get_by_role(
        "switch", name="Показывать номер слайда", exact=True
    )
    expect(enable_switch).not_to_be_checked(timeout=10_000)
    expect(authed_page.get_by_text("Текущий слайд", exact=True)).to_be_disabled()
    expect(authed_page.get_by_text("Все слайды", exact=True)).to_be_disabled()
    expect(_board_numeration(authed_page)).to_have_count(0)

    _select_current_slide_numeration(authed_page)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="current", slide_id=2) is not None
            and _find_branding_numeration(payload, scope="all") is None
            and _numeration_settings(payload).get("isEnable") is True
            and _numeration_settings(payload).get("scope") == "current"
        ),
        description="current scope сохранён только для стабильного slideId=2",
    )
    assert _find_branding_numeration(persisted, scope="current", slide_id=2) is not None

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    expect(_current_board(authed_page).get_by_text("2", exact=True)).to_be_visible(
        timeout=10_000
    )
    _activate_slide(authed_page, 3, 3)
    expect(_board_numeration(authed_page)).to_have_count(0)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-STATE-002: a newly added slide inherits global live-order numeration")
def test_editor_new_slide_inherits_global_numeration_and_live_order(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 3, 3)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="global scope сохранён до добавления слайда",
    )

    _add_slide_from_available_template(authed_page)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            len(payload.get("slides", [])) == 4
            and any(slide.get("order") == 4 for slide in payload.get("slides", []))
            and _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("scope") == "all"
        ),
        description="новый четвёртый слайд и global scope сохранены",
    )
    new_slide = next(slide for slide in persisted["slides"] if slide.get("order") == 4)
    new_slide_id = int(new_slide["id"])
    _activate_slide(authed_page, new_slide_id, 4)
    expect(_current_board(authed_page).get_by_text("4", exact=True)).to_be_visible(
        timeout=10_000
    )
    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, new_slide_id, 4)
    expect(_current_board(authed_page).get_by_text("4", exact=True)).to_be_visible(
        timeout=10_000
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-STATE-002: OFF-created slides become 1..N in the ordinary Editor mode")
def test_editor_off_created_slides_receive_full_sequence_in_edit_mode(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    initial_payload = _release_candidate_presentation_json()
    initial_payload["slides"] = initial_payload["slides"][:1]
    initial_payload["slideMaxId"] = 1
    initial_payload["maxId"] = SHAPE_ID
    set_presentation_json(
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        initial_payload,
    )
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    expect(_board_numeration(authed_page)).to_have_count(0)

    for expected_count in (2, 3):
        _add_slide_from_available_template(authed_page)
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            editor_release_candidate_presentation,
            lambda payload, count=expected_count: (
                len(payload.get("slides", [])) == count
                and _find_branding_numeration(payload) is None
            ),
            description=(
                f"при OFF создано {expected_count} слайда без branding-нумерации"
            ),
        )

    created_while_off = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            len(payload.get("slides", [])) == 3
            and _find_branding_numeration(payload) is None
        ),
        description="три слайда существуют при выключенной нумерации",
    )
    slides = sorted(created_while_off["slides"], key=lambda slide: slide["order"])

    active = slides[-1]
    _activate_slide(authed_page, int(active["id"]), int(active["order"]))
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    _enable_title_numeration(authed_page)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            len(payload.get("slides", [])) == 3
            and _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("scope") == "all"
            and _numeration_settings(payload).get("isEnableTitle") is True
        ),
        description="OFF -> ALL применил последовательность к трём слайдам",
    )
    slides = sorted(persisted["slides"], key=lambda slide: slide["order"])
    for slide in slides:
        slide_id = int(slide["id"])
        order = int(slide["order"])
        _activate_slide(authed_page, slide_id, order)
        expect(_current_board(authed_page).get_by_text(str(order), exact=True)).to_be_visible(
            timeout=10_000
        )

    authed_page.reload(wait_until="domcontentloaded")
    for slide in slides:
        slide_id = int(slide["id"])
        order = int(slide["order"])
        _activate_slide(authed_page, slide_id, order)
        expect(_current_board(authed_page).get_by_text(str(order), exact=True)).to_be_visible(
            timeout=10_000
        )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-STRUCT-DUPLICATE-001: duplicating a slide recalculates canvas numbers live")
def test_editor_duplicate_recalculates_canvas_numeration_live(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    _enable_title_numeration(authed_page)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("isEnableTitle") is True
        ),
        description="глобальная нумерация 1..3 сохранена до дублирования",
    )

    _duplicate_slide_via_context_menu(
        authed_page,
        2,
        2,
    )
    duplicated = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: len(payload.get("slides", [])) == 4,
        description="дублирование через левую панель создало четвёртый слайд",
    )
    duplicated_slides = sorted(duplicated["slides"], key=lambda slide: slide["order"])
    assert [slide["order"] for slide in duplicated_slides] == [1, 2, 3, 4]
    for slide in duplicated_slides:
        slide_id = int(slide["id"])
        order = int(slide["order"])
        _activate_slide(authed_page, slide_id, order)
        expect(_board_numeration(authed_page)).to_contain_text(
            str(order), timeout=10_000
        )

    authed_page.reload(wait_until="domcontentloaded")
    for slide in duplicated_slides:
        slide_id = int(slide["id"])
        order = int(slide["order"])
        _activate_slide(authed_page, slide_id, order)
        expect(_board_numeration(authed_page)).to_contain_text(
            str(order), timeout=10_000
        )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-STRUCT-DUPLICATE-002: title-only numeration stays on the title slide")
@pytest.mark.xfail(
    strict=True,
    reason="external task: duplicated title slide inherits title-only numeration on olddev",
    raises=EditorTitleOnlyNumerationDuplicateStageDefect,
)
def test_editor_duplicate_does_not_copy_title_only_numeration(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 1, 1)
    _open_branding_numeration(authed_page)
    _enable_numeration_feature(authed_page)
    _enable_title_numeration(authed_page)
    current_slide = authed_page.get_by_text("Текущий слайд", exact=True)
    expect(current_slide).to_be_enabled(timeout=10_000)
    current_slide.click()
    title_only = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="current", slide_id=1)
            is not None
            and _find_branding_numeration(payload, scope="all") is None
            and _numeration_settings(payload).get("scope") == "current"
            and _numeration_settings(payload).get("isEnableTitle") is True
        ),
        description="нумерация включена только на титульном слайде",
    )
    assert _find_branding_numeration(title_only, slide_id=2) is None
    assert _find_branding_numeration(title_only, slide_id=3) is None
    for slide_id, order in ((2, 2), (3, 3)):
        _activate_slide(authed_page, slide_id, order)
        expect(_board_numeration(authed_page)).to_have_count(0, timeout=10_000)

    _duplicate_slide_via_context_menu(authed_page, 1, 1)
    duplicated = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: len(payload.get("slides", [])) == 4,
        description="титульный слайд дублирован",
    )
    clone = next(
        slide for slide in duplicated["slides"] if int(slide["id"]) not in {1, 2, 3}
    )
    clone_id = int(clone["id"])
    clone_order = int(clone["order"])

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, clone_id, clone_order)
    clone_numeration = _board_numeration(authed_page)
    try:
        expect(clone_numeration).to_have_count(0, timeout=5_000)
    except AssertionError as exc:
        if clone_numeration.count() == 1 and clone_numeration.is_visible():
            leaked = _find_branding_numeration(
                get_presentation_json(
                    api_client,
                    auth_token,
                    editor_release_candidate_presentation,
                ),
                slide_id=clone_id,
            )
            leaked_summary = None
            if leaked is not None:
                leaked_summary = {
                    "id": leaked.get("id"),
                    "slideId": leaked.get("slideId"),
                    "brandingScope": leaked.get("brandingScope"),
                    "referenceId": leaked.get("referenceId"),
                }
            raise EditorTitleOnlyNumerationDuplicateStageDefect(
                "Дубликат титульного слайда стал обычным слайдом, но сохранил "
                "нумерацию; persisted item="
                + json.dumps(leaked_summary, ensure_ascii=False, sort_keys=True)
            ) from exc
        raise

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, clone_id, clone_order)
    expect(_board_numeration(authed_page)).to_have_count(0, timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("BRANDING-VISIBILITY-001: Layers visibility is local to the selected slide")
@pytest.mark.parametrize(
    ("branding_subtype", "layer_name"),
    [
        pytest.param("logo", "Логотип", id="logo"),
        pytest.param("numeration", "Нумерация", id="numeration"),
    ],
)
def test_editor_hiding_global_branding_layer_affects_only_current_slide(
    authed_page: Page,
    ui_base_url,
    editor_branding_visibility_presentation,
    api_client,
    auth_token,
    branding_subtype: str,
    layer_name: str,
    tmp_path: Path,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_branding_visibility_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    if branding_subtype == "logo":
        _upload_global_logo(authed_page, tmp_path)
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            editor_branding_visibility_presentation,
            lambda payload: _find_branding_item(payload, "logo", scope="all") is not None,
            description="логотип применён ко всем слайдам",
        )
    else:
        _open_branding_numeration(authed_page)
        _enable_global_numeration(authed_page)
        _enable_title_numeration(authed_page)
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            editor_branding_visibility_presentation,
            lambda payload: _find_branding_numeration(payload, scope="all") is not None,
            description="глобальная нумерация сохранена перед проверкой видимости branding",
        )
    _close_branding_numeration(authed_page)

    for slide_id, order in ((1, 1), (2, 2), (3, 3)):
        _activate_slide(authed_page, slide_id, order)
        expect(_board_branding(authed_page, branding_subtype)).to_be_visible(
            timeout=10_000
        )

    _activate_slide(authed_page, 2, 2)
    shape = _current_item(authed_page, SHAPE_IDS[1])
    shape.click(trial=True)
    shape.click()
    _open_layers_panel(authed_page)
    _toggle_layer_visibility(authed_page, layer_name)
    expect(_board_branding(authed_page, branding_subtype)).to_be_hidden(
        timeout=10_000
    )
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_branding_visibility_presentation,
        lambda payload: (
            (global_item := _find_branding_item(
                payload,
                branding_subtype,
                scope="all",
            ))
            is not None
            and global_item.get("isHidden") is not True
            and (slide_entry := _find_slide_entry(payload, 2, int(global_item["id"])))
            is not None
            and slide_entry.get("isHidden") is True
        ),
        description=(
            f"{layer_name}: глобальный слой остался видимым, а для слайда 2 "
            "сохранено локальное скрытое переопределение"
        ),
    )

    hidden_on_other_slides: list[int] = []
    for slide_id, order in ((1, 1), (3, 3)):
        _activate_slide(authed_page, slide_id, order)
        branding = _board_branding(authed_page, branding_subtype)
        try:
            expect(branding).to_be_visible(timeout=5_000)
        except AssertionError:
            if branding.count() == 0 or branding.is_hidden():
                hidden_on_other_slides.append(slide_id)
                continue
            raise

    global_item = _find_branding_item(persisted, branding_subtype, scope="all")
    if (
        hidden_on_other_slides == [1, 3]
        and global_item is not None
        and global_item.get("isHidden") is True
    ):
        raise EditorBrandingVisibilityScopeStageDefect(
            f"Скрытие {layer_name} на слайде 2 записано в общий branding item "
            "и скрыло объект на слайдах 1 и 3"
        )

    assert hidden_on_other_slides == [], (
        f"Слой {layer_name} должен оставаться видимым на слайдах 1 и 3; "
        f"скрыт на {hidden_on_other_slides}"
    )
    authed_page.reload(wait_until="domcontentloaded")
    for slide_id, order, should_be_visible in (
        (1, 1, True),
        (2, 2, False),
        (3, 3, True),
    ):
        _activate_slide(authed_page, slide_id, order)
        branding = _board_branding(authed_page, branding_subtype)
        if should_be_visible:
            try:
                expect(branding).to_be_visible(timeout=10_000)
            except AssertionError as exc:
                reloaded_payload = get_presentation_json(
                    api_client,
                    auth_token,
                    editor_branding_visibility_presentation,
                )
                global_after_reload = _find_branding_item(
                    reloaded_payload,
                    branding_subtype,
                    scope="all",
                )
                local_hidden = (
                    _find_slide_entry(
                        reloaded_payload,
                        2,
                        int(global_after_reload["id"]),
                    )
                    if global_after_reload is not None
                    else None
                )
                if (
                    branding_subtype == "logo"
                    and global_after_reload is not None
                    and global_after_reload.get("isHidden") is not True
                    and local_hidden is not None
                    and local_hidden.get("isHidden") is True
                ):
                    raise EditorBrandingLogoReloadStageDefect(
                        "После reload persisted global logo остаётся видимым, "
                        "local override слайда 2 остаётся скрытым, но DOM соседнего "
                        f"слайда {slide_id} не содержит [data-branding-logo]"
                    ) from exc
                raise
        else:
            expect(branding).to_be_hidden(timeout=10_000)

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-SELECTION-001: marquee excludes numeration reserved for individual selection")
@pytest.mark.xfail(
    strict=True,
    reason="27788: selection area includes numeration on olddev",
    raises=EditorNumerationMarqueeStageDefect,
)
def test_editor_marquee_excludes_numeration_and_protected_shapes(
    authed_page: Page,
    ui_base_url,
    editor_numeration_selection_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_numeration_selection_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_numeration_selection_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="глобальная нумерация сохранена перед marquee selection",
    )
    numeration = _find_branding_numeration(persisted, scope="all")
    assert numeration is not None
    assert _find_persisted_item(persisted, LOCKED_SELECTION_SHAPE_ID) is not None
    hidden_before = _find_persisted_item(persisted, HIDDEN_SELECTION_SHAPE_ID)
    assert hidden_before is not None and hidden_before.get("isHidden") is True
    _close_branding_numeration(authed_page)
    _activate_slide(authed_page, 2, 2)

    item_box = _current_item(authed_page, int(numeration["id"])).bounding_box()
    assert item_box, "Не удалось измерить нумерацию"
    _drag_selection_area_around(authed_page, item_box)

    selection = _current_board(authed_page).locator("#selection")
    try:
        expect(selection).to_be_hidden(timeout=3_000)
    except AssertionError as exc:
        raise EditorNumerationMarqueeStageDefect(
            "Рамка вокруг нумерации создала массовое выделение; "
            "нумерация должна выбираться только индивидуальным кликом"
        ) from exc

    unlocked_item = _current_item(authed_page, SHAPE_IDS[1])
    unlocked_box = unlocked_item.bounding_box()
    assert unlocked_box, "Не удалось измерить обычную незаблокированную фигуру"
    _drag_selection_area_around(authed_page, unlocked_box)
    expect(selection).to_be_visible(timeout=10_000)
    selection_box = selection.bounding_box()
    assert selection_box is not None
    _assert_bounds_close(
        selection_box,
        _expanded_bounds(unlocked_box, SELECTION_PADDING_PX),
    )

    authed_page.keyboard.press("Delete")
    deleted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_numeration_selection_presentation,
        lambda payload: _find_persisted_item(payload, SHAPE_IDS[1]) is None,
        description="Delete после marquee удалил только обычную видимую фигуру",
    )
    assert _find_branding_numeration(deleted, scope="all") is not None
    assert _find_persisted_item(deleted, LOCKED_SELECTION_SHAPE_ID) is not None
    hidden_after = _find_persisted_item(deleted, HIDDEN_SELECTION_SHAPE_ID)
    assert hidden_after is not None and hidden_after.get("isHidden") is True
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-SELECTION-002: select-all deletes only visible unlocked regular items")
def test_editor_select_all_excludes_numeration_locked_and_hidden_shapes(
    authed_page: Page,
    ui_base_url,
    editor_numeration_selection_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_numeration_selection_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_numeration_selection_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="глобальная нумерация сохранена перед Ctrl/Cmd+A",
    )
    locked_before = _find_persisted_item(persisted, LOCKED_SELECTION_SHAPE_ID)
    assert locked_before is not None
    hidden_before = _find_persisted_item(persisted, HIDDEN_SELECTION_SHAPE_ID)
    assert hidden_before is not None and hidden_before.get("isHidden") is True
    _close_branding_numeration(authed_page)
    _activate_slide(authed_page, 2, 2)

    authed_page.keyboard.press("ControlOrMeta+A")
    selection = _current_board(authed_page).locator("#selection")
    expect(selection).to_be_visible(timeout=10_000)
    selection_box = selection.bounding_box()
    unlocked_box = _current_item(authed_page, SHAPE_IDS[1]).bounding_box()
    assert selection_box is not None and unlocked_box is not None
    _assert_bounds_close(
        selection_box,
        _expanded_bounds(unlocked_box, SELECTION_PADDING_PX),
    )
    authed_page.keyboard.press("Delete")
    deleted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_numeration_selection_presentation,
        lambda payload: _find_persisted_item(payload, SHAPE_IDS[1]) is None,
        description="Ctrl/Cmd+A включил unlocked shape в удаляемый selection",
    )
    assert _find_branding_numeration(deleted, scope="all") is not None
    locked_after = _find_persisted_item(deleted, LOCKED_SELECTION_SHAPE_ID)
    assert locked_after is not None
    assert math.isclose(
        float(locked_after["left"]),
        float(locked_before["left"]),
        abs_tol=1,
    )
    hidden_after = _find_persisted_item(deleted, HIDDEN_SELECTION_SHAPE_ID)
    assert hidden_after is not None and hidden_after.get("isHidden") is True
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-SELECTION-003: numeration remains individually selectable and editable")
def test_editor_numeration_is_individually_selectable_and_editable(
    authed_page: Page,
    ui_base_url,
    editor_numeration_selection_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_numeration_selection_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_numeration_selection_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="глобальная нумерация сохранена перед индивидуальным выбором",
    )
    numeration = _find_branding_numeration(persisted, scope="all")
    assert numeration is not None
    numeration_id = int(numeration["id"])
    _close_branding_numeration(authed_page)
    _activate_slide(authed_page, 2, 2)

    item, editor = _numeration_editor(authed_page, numeration_id)
    item_box = item.bounding_box()
    assert item_box, "Не удалось измерить нумерацию"
    item.click(trial=True, position={"x": 1, "y": 1})
    item.click(position={"x": 1, "y": 1})
    selection = _current_board(authed_page).locator("#selection")
    expect(selection).to_be_visible(timeout=10_000)
    selection_box = selection.bounding_box()
    assert selection_box is not None
    _assert_bounds_close(
        selection_box,
        _expanded_bounds(item_box, SELECTION_PADDING_PX),
    )

    edited_text = "Индивидуальный номер"
    editor.fill(edited_text)
    editor.press("Enter")
    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_numeration_selection_presentation,
        lambda payload: (
            (local := _find_branding_numeration(payload, scope="current", slide_id=2))
            is not None
            and _plain_numeration_value(local) == edited_text
        ),
        description="индивидуально отредактированная нумерация сохранена для текущего слайда",
    )
    assert _find_branding_numeration(saved, scope="all") is not None
    assert_editor_health(authed_page, failures, console)


@allure.story("NUM-STRUCT-DELETE-001: deleting the first slide recalculates order and title rule")
def test_editor_deleting_first_slide_recalculates_global_numeration(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("isEnableTitle") is False
        ),
        description="global scope включён, титульный номер выключен",
    )

    _delete_slide_via_context_menu(authed_page, slide_id=1, order=1)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            [(slide.get("id"), slide.get("order")) for slide in payload.get("slides", [])]
            == [(2, 1), (3, 2)]
            and _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("scope") == "all"
            and _numeration_settings(payload).get("isEnableTitle") is False
        ),
        description="после удаления первого слайда order и global item пересчитаны",
    )
    assert [(slide["id"], slide["order"]) for slide in persisted["slides"]] == [
        (2, 1),
        (3, 2),
    ]
    _activate_slide(authed_page, 2, 1)
    expect(_board_numeration(authed_page)).to_have_count(0)
    _activate_slide(authed_page, 3, 2)
    expect(_current_board(authed_page).get_by_text("2", exact=True)).to_be_visible(
        timeout=10_000
    )
    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 1)
    expect(_board_numeration(authed_page)).to_have_count(0)
    _activate_slide(authed_page, 3, 2)
    expect(_current_board(authed_page).get_by_text("2", exact=True)).to_be_visible(
        timeout=10_000
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-STRUCT-MOVE-001: moving the last slide to first recalculates all numbers")
def test_editor_moving_last_slide_to_first_recalculates_global_numeration(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("isEnableTitle") is False
        ),
        description="global scope включён перед перестановкой",
    )

    _drag_slide_before(
        authed_page,
        source_id=3,
        source_order=3,
        target_id=1,
        target_order=1,
    )
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            [(slide.get("id"), slide.get("order")) for slide in payload.get("slides", [])]
            == [(3, 1), (1, 2), (2, 3)]
            and _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("isEnableTitle") is False
        ),
        description="last-to-first order и global scope сохранены",
    )
    assert [(slide["id"], slide["order"]) for slide in persisted["slides"]] == [
        (3, 1),
        (1, 2),
        (2, 3),
    ]
    _activate_slide(authed_page, 3, 1)
    expect(_board_numeration(authed_page)).to_have_count(0)
    _activate_slide(authed_page, 1, 2)
    expect(_current_board(authed_page).get_by_text("2", exact=True)).to_be_visible(
        timeout=10_000
    )
    _activate_slide(authed_page, 2, 3)
    expect(_current_board(authed_page).get_by_text("3", exact=True)).to_be_visible(
        timeout=10_000
    )
    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 3, 1)
    expect(_board_numeration(authed_page)).to_have_count(0)
    _activate_slide(authed_page, 2, 3)
    expect(_current_board(authed_page).get_by_text("3", exact=True)).to_be_visible(
        timeout=10_000
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-TITLE-001: title visibility changes without disabling global numeration")
def test_editor_title_numeration_can_be_enabled_and_disabled_independently(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)

    title_switch = authed_page.get_by_role(
        "switch",
        name="Показывать номер слайда на титульном слайде",
        exact=True,
    )
    if title_switch.get_attribute("aria-checked") != "true":
        title_switch.click()
    expect(title_switch).to_be_checked(timeout=10_000)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("isEnableTitle") is True
        ),
        description="показ номера на титульном слайде сохранён",
    )
    _activate_slide(authed_page, 1, 1)
    expect(_current_board(authed_page).get_by_text("1", exact=True)).to_be_visible(
        timeout=10_000
    )

    _disable_numeration_switch(
        authed_page,
        "Показывать номер слайда на титульном слайде",
    )
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("isEnable") is True
            and _numeration_settings(payload).get("scope") == "all"
            and _numeration_settings(payload).get("isEnableTitle") is False
        ),
        description="титульный номер скрыт без отключения global scope",
    )
    assert _find_branding_numeration(persisted, scope="all") is not None
    expect(_board_numeration(authed_page)).to_have_count(0)

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 1, 1)
    expect(_board_numeration(authed_page)).to_have_count(0)
    _activate_slide(authed_page, 2, 2)
    expect(_current_board(authed_page).get_by_text("2", exact=True)).to_be_visible(
        timeout=10_000
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-HISTORY-002: local numeration text supports undo, redo and reload")
def test_editor_local_numeration_text_undo_redo_and_reload(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    initial = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="global item создан перед проверкой истории",
    )
    global_item = _find_branding_numeration(initial, scope="all")
    assert global_item is not None

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    _, editor = _numeration_editor(authed_page, int(global_item["id"]))
    edited_text = "Раздел"
    editor.fill(edited_text)
    editor.press("Enter")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            (local := _find_branding_numeration(payload, scope="current", slide_id=2))
            is not None
            and edited_text in str(local.get("value", ""))
        ),
        description="локальное текстовое переопределение сохранено до undo",
    )

    undo = authed_page.get_by_role("button", name="Undo action", exact=True)
    expect(undo).to_be_enabled(timeout=10_000)
    undo.click()
    expect(_current_board(authed_page).get_by_text("2", exact=True)).to_be_visible(
        timeout=10_000
    )
    redo = authed_page.get_by_role("button", name="Redo action", exact=True)
    expect(redo).to_be_enabled(timeout=10_000)
    redo.click()
    expect(_current_board(authed_page).get_by_text(edited_text, exact=True)).to_be_visible(
        timeout=10_000
    )

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            (local := _find_branding_numeration(payload, scope="current", slide_id=2))
            is not None
            and edited_text in str(local.get("value", ""))
        ),
        description="redo-состояние снова сохранено",
    )
    local_item = _find_branding_numeration(persisted, scope="current", slide_id=2)
    assert local_item is not None

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    expect(_current_board(authed_page).get_by_text(edited_text, exact=True)).to_be_visible(
        timeout=10_000
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-TEXT-001: empty numeration text is a durable lower boundary")
def test_editor_empty_numeration_text_persists_after_reload(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    initial = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="global item создан перед вводом пустого значения",
    )
    global_item = _find_branding_numeration(initial, scope="all")
    assert global_item is not None

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    _, editor = _numeration_editor(authed_page, int(global_item["id"]))
    editor.fill("")
    expect(editor).to_have_text("")
    editor.press("Enter")
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            (local := _find_branding_numeration(payload, scope="current", slide_id=2))
            is not None
            and _plain_numeration_value(local) == ""
        ),
        description="пустое локальное значение сохранено через Editor commit-path",
        timeout_ms=30_000,
    )
    local_item = _find_branding_numeration(persisted, scope="current", slide_id=2)
    assert local_item is not None
    assert _plain_numeration_value(local_item) == ""

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    _, reloaded_editor = _numeration_editor(
        authed_page, int(local_item["id"])
    )
    expect(reloaded_editor).to_have_text("", timeout=10_000)

    _open_branding_numeration(authed_page)
    _disable_numeration_switch(authed_page, "Показывать номер слайда")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload) is None
            and _numeration_settings(payload).get("isEnable") is False
        ),
        description="пустой маркер удалён штатным отключением нумерации",
    )
    expect(_board_numeration(authed_page)).to_have_count(0)

    _select_current_slide_numeration(authed_page)
    restored = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="current", slide_id=2) is not None
        ),
        description="повторное применение current scope восстановило маркер",
    )
    restored_item = _find_branding_numeration(restored, scope="current", slide_id=2)
    assert restored_item is not None
    expect(_current_board(authed_page).get_by_text("2", exact=True)).to_be_visible(
        timeout=10_000
    )

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    expect(_current_board(authed_page).get_by_text("2", exact=True)).to_be_visible(
        timeout=10_000
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.label("source_task", "27788")
@allure.story("EDITOR-SLIDE-NUMERATION-REFLOW: edited numeration wraps, grows and persists")
def test_editor_numeration_text_wraps_grows_and_persists(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)

    initial_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="блок нумерации создан",
    )
    initial_persisted_item = _find_branding_numeration(initial_payload, scope="all")
    assert initial_persisted_item is not None
    numeration_item_id = int(initial_persisted_item["id"])
    initial_persisted_height = float(initial_persisted_item["height"])

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)

    item = authed_page.locator(
        f'#editorLayer #board[data-cur-board="current"] #item_parent[data-id="{numeration_item_id}"]'
    )
    expect(item).to_be_visible(timeout=10_000)
    numeration = item.locator("[data-branding-numeration]")
    expect(numeration).to_be_visible(timeout=10_000)
    editor = numeration.locator(".ProseMirror")
    expect(editor).to_have_attribute("contenteditable", "true", timeout=10_000)
    initial_box = item.bounding_box()
    assert initial_box, "Не удалось измерить исходный блок нумерации"

    edited_text = (
        "Раздел с очень длинным названием и "
        + "НепрерывнаяПоследовательностьБезПробелов27788" * 5
    )
    editor.fill(edited_text)
    expect(editor).to_have_text(edited_text)
    authed_page.wait_for_function(
        "([element, initialHeight]) => element.getBoundingClientRect().height > initialHeight + 1",
        arg=[item.element_handle(), initial_box["height"]],
    )
    grown_box = item.bounding_box()
    assert grown_box and grown_box["height"] > initial_box["height"] + 1
    assert editor.evaluate("element => element.scrollWidth <= element.clientWidth + 1"), (
        "Текст нумерации вышел за ширину редактируемого блока"
    )
    editor.press("Enter")

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            (numeration_item := _find_branding_numeration(payload, scope="current", slide_id=2)) is not None
            and edited_text in str(numeration_item.get("value", ""))
            and float(numeration_item.get("height", 0)) > initial_persisted_height
        ),
        description="текст и увеличенная высота нумерации сохранены",
    )
    persisted_item = _find_branding_numeration(persisted, scope="current", slide_id=2)
    assert persisted_item is not None
    assert float(persisted_item["height"]) > initial_persisted_height
    persisted_item_id = int(persisted_item["id"])

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    reloaded_item = authed_page.locator(
        f'#editorLayer #board[data-cur-board="current"] #item_parent[data-id="{persisted_item_id}"]'
    )
    reloaded_numeration = reloaded_item.locator("[data-branding-numeration]")
    expect(reloaded_numeration).to_contain_text(edited_text, timeout=10_000)
    reloaded_box = reloaded_item.bounding_box()
    assert reloaded_box and reloaded_box["height"] > initial_box["height"] + 1
    reloaded_editor = reloaded_numeration.locator(".ProseMirror")
    assert reloaded_editor.evaluate("element => element.scrollHeight <= element.clientHeight + 1"), (
        "Сохранённый текст нумерации обрезан по вертикали после reload"
    )
    assert reloaded_editor.evaluate("element => element.scrollWidth <= element.clientWidth + 1"), (
        "Сохранённый текст нумерации вышел за ширину блока после reload"
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("FT17/NUM-PREVIEW-001: ordinary Editor and built-in slideshow render the same sequence")
def test_editor_preview_preserves_numeration_sequence(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    _enable_title_numeration(authed_page)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("isEnableTitle") is True
        ),
        description="нумерация сохранена перед открытием preview",
    )

    slides = sorted(persisted["slides"], key=lambda slide: slide["order"])
    for slide in slides:
        slide_id = int(slide["id"])
        order = int(slide["order"])
        _activate_slide(authed_page, slide_id, order)
        expect(_board_numeration(authed_page)).to_contain_text(
            str(order), timeout=10_000
        )

    first_slide = slides[0]
    _activate_slide(authed_page, int(first_slide["id"]), 1)
    authed_page.get_by_test_id("preview-button").click()
    preview_board = authed_page.locator("#parent #board")
    expect(preview_board).to_be_visible(timeout=10_000)
    expect(preview_board.locator("[data-branding-numeration]")).to_contain_text(
        "1", timeout=10_000
    )
    expect(authed_page.get_by_text("01 / 03", exact=True)).to_be_visible(
        timeout=10_000
    )

    authed_page.keyboard.press("ArrowRight")
    expect(preview_board.locator("[data-branding-numeration]")).to_contain_text(
        "2", timeout=10_000
    )
    expect(authed_page.get_by_text("02 / 03", exact=True)).to_be_visible(
        timeout=10_000
    )
    authed_page.keyboard.press("ArrowRight")
    expect(preview_board.locator("[data-branding-numeration]")).to_contain_text(
        "3", timeout=10_000
    )
    expect(authed_page.get_by_text("03 / 03", exact=True)).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("FT17/NUM-MODE-001: share-link viewing mode renders the same automatic slide numbers")
def test_editor_public_link_view_preserves_numeration_sequence(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
    browser_name,
    tmp_path_factory,
    primary_ui_role,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    _enable_title_numeration(authed_page)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("isEnableTitle") is True
        ),
        description="нумерация сохранена перед созданием публичной ссылки",
    )
    authed_page.reload(wait_until="domcontentloaded")
    expect(_current_board(authed_page)).to_be_visible(timeout=20_000)

    authed_page.get_by_test_id("export-btn").click()
    link_action = authed_page.get_by_text("Ссылка", exact=True)
    expect(link_action).to_be_visible(timeout=10_000)
    authed_page.mouse.move(5, 5)
    export_tooltip = authed_page.locator("div.tooltip-box").filter(has_text="Экспорт")
    expect(export_tooltip).to_be_hidden(timeout=10_000)
    link_action.click(trial=True)
    with authed_page.expect_popup(timeout=30_000) as popup_info:
        link_action.click()

    opened_page = popup_info.value
    opened_page.wait_for_load_state("domcontentloaded", timeout=30_000)
    public_url = opened_page.url
    assert public_url != "about:blank"
    public_slug = public_url.rstrip("/").rsplit("/", 1)[-1]
    assert not public_slug.isdigit(), (
        "Editor открыл owner-only numeric preview вместо передаваемой ссылки"
    )
    opened_page.close()

    browser = authed_page.context.browser
    assert browser is not None, "Playwright browser недоступен для isolated public context"
    viewer_role = (
        PRIMARY_ACCOUNT
        if primary_ui_role.email_variable == SECOND_ACCOUNT.email_variable
        else SECOND_ACCOUNT
    )
    viewer_storage_state = build_role_auth_storage_state(
        browser,
        browser_name,
        tmp_path_factory,
        role_spec=viewer_role,
        directory_name="ui_public_link_viewer_auth",
    )
    public_context = browser.new_context(storage_state=viewer_storage_state)
    public_page = public_context.new_page()
    try:
        public_page.goto(public_url, wait_until="domcontentloaded", timeout=30_000)
        top_page_inventory = {
            "pathname": public_page.evaluate("() => location.pathname"),
            "text": public_page.locator("body").inner_text(timeout=10_000)[:500],
            "iframe_count": public_page.locator("iframe").count(),
        }
        allure.attach(
            json.dumps(top_page_inventory, ensure_ascii=False, indent=2),
            name="public-view-top-page-inventory",
            attachment_type=allure.attachment_type.JSON,
        )
        allure.attach(
            public_page.screenshot(full_page=True),
            name="public-view-top-page",
            attachment_type=allure.attachment_type.PNG,
        )
        public_iframe = public_page.locator("iframe.PresentationFrame__iframe")
        expect(public_iframe).to_be_visible(timeout=20_000)
        public_frame = public_page.frame_locator("iframe.PresentationFrame__iframe")
        public_frame_body = public_frame.locator("body")
        expect(public_frame_body).to_be_visible(timeout=20_000)
        frame_dom_inventory = public_frame_body.evaluate(
            """body => ({
                text: body.innerText.slice(0, 500),
                ids: [...body.querySelectorAll('[id]')].map(element => element.id),
                testIds: [...body.querySelectorAll('[data-testid]')]
                    .map(element => element.getAttribute('data-testid')),
            })"""
        )
        allure.attach(
            json.dumps(frame_dom_inventory, ensure_ascii=False, indent=2),
            name="public-view-frame-dom-inventory",
            attachment_type=allure.attachment_type.JSON,
        )
        allure.attach(
            public_page.screenshot(full_page=True),
            name="public-view-page",
            attachment_type=allure.attachment_type.PNG,
        )
        public_board = public_frame.locator("#parent #board")
        expect(public_board).to_be_visible(timeout=20_000)
        next_slide = public_frame.locator(
            'button:has(svg[style*="scaleX(-1)"])'
        )
        expect(next_slide).to_have_count(1, timeout=10_000)
        next_slide.click(trial=True)
        for expected_number in ("1", "2", "3"):
            expect(
                public_board.locator("[data-branding-numeration]")
            ).to_contain_text(expected_number, timeout=10_000)
            if expected_number != "3":
                next_slide.click()
    finally:
        public_context.close()
        Path(viewer_storage_state).unlink(missing_ok=True)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-TEXT-004: one-character and representative Unicode values persist")
@pytest.mark.parametrize("edited_text", ["A", "№ 2 / § ✓ — тест"])
def test_editor_minimal_and_unicode_numeration_text_persist(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
    edited_text: str,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    initial = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="global item создан перед проверкой текстовой границы",
    )
    global_item = _find_branding_numeration(initial, scope="all")
    assert global_item is not None

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    _, editor = _numeration_editor(authed_page, int(global_item["id"]))
    editor.fill(edited_text)
    editor.press("Enter")
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            (local := _find_branding_numeration(payload, scope="current", slide_id=2))
            is not None
            and _plain_numeration_value(local) == edited_text
        ),
        description=f"значение {edited_text!r} сохранено без нормализации",
    )
    local_item = _find_branding_numeration(persisted, scope="current", slide_id=2)
    assert local_item is not None

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    expect(
        _current_board(authed_page).get_by_text(edited_text, exact=True)
    ).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-NFR-002: numeration transitions do not reload the Editor")
def test_editor_numeration_transitions_do_not_reload_main_frame(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    initial_url = authed_page.url
    document_identity = authed_page.evaluate(
        """() => {
            window.__qaNumerationDocumentIdentity = `27788-${Date.now()}`;
            return {
                sentinel: window.__qaNumerationDocumentIdentity,
                timeOrigin: performance.timeOrigin,
            };
        }"""
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="global scope сохранён без reload",
    )
    _disable_numeration_switch(authed_page, "Показывать номер слайда")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload) is None
            and _numeration_settings(payload).get("isEnable") is False
        ),
        description="OFF сохранён без reload",
    )

    assert authed_page.url == initial_url
    assert authed_page.evaluate(
        """() => ({
            sentinel: window.__qaNumerationDocumentIdentity,
            timeOrigin: performance.timeOrigin,
        })"""
    ) == document_identity
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-VISUAL-001: task-approved compact placeholder layout persists")
def test_editor_default_numeration_placeholder_matches_accepted_layout(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="компактный default placeholder сохранён",
    )
    item = _find_branding_numeration(persisted, scope="all")
    slide = next(slide for slide in persisted["slides"] if int(slide["id"]) == 2)
    assert item is not None
    font_size = float((_numeration_settings(persisted).get("font") or {})["fontSize"])
    expected_height = math.ceil(font_size * 1.2)
    expected_geometry = {
        "width": 50.0,
        "height": float(expected_height),
        "left": float(slide["width"]) - 25.0 - 50.0,
        "top": float(slide["height"]) - 33.0 - expected_height,
    }
    assert all(
        math.isclose(float(item[key]), expected, abs_tol=0.01)
        for key, expected in expected_geometry.items()
    ), f"Default placeholder geometry отличается: actual={item}, expected={expected_geometry}"

    item_id = int(item["id"])
    rendered_item = authed_page.locator(
        f'#editorLayer #board[data-cur-board="current"] #item_parent[data-id="{item_id}"]'
    )
    expect(rendered_item).to_be_visible(timeout=10_000)
    board_box = _current_board(authed_page).bounding_box()
    item_box = rendered_item.bounding_box()
    assert board_box and item_box
    assert item_box["x"] >= board_box["x"] - 1
    assert item_box["y"] >= board_box["y"] - 1
    assert item_box["x"] + item_box["width"] <= board_box["x"] + board_box["width"] + 1
    assert item_box["y"] + item_box["height"] <= board_box["y"] + board_box["height"] + 1

    authed_page.reload(wait_until="domcontentloaded")
    _activate_slide(authed_page, 2, 2)
    reloaded = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="default placeholder доступен после reload",
    )
    reloaded_item = _find_branding_numeration(reloaded, scope="all")
    assert reloaded_item is not None
    assert all(
        math.isclose(float(reloaded_item[key]), expected, abs_tol=0.01)
        for key, expected in expected_geometry.items()
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-NFR-003: default numeration typography is 10 px Regular")
@pytest.mark.xfail(
    strict=True,
    reason="27788: default numeration uses 20 px instead of Wiki NFR03 value 10",
    raises=EditorDefaultNumerationTypographyStageDefect,
)
def test_editor_default_numeration_typography_matches_requirement(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: _find_branding_numeration(payload, scope="all") is not None,
        description="default typography сохранена в branding item",
    )
    item = _find_branding_numeration(persisted, scope="all")
    assert item is not None
    default_font = _numeration_settings(persisted).get("font") or {}

    rendered = _board_numeration(authed_page)
    expect(rendered).to_be_visible(timeout=10_000)
    rendered_text = rendered.locator(".ProseMirror")
    expect(rendered_text).to_be_visible(timeout=10_000)
    computed = rendered_text.evaluate(
        "element => ({fontSize: getComputedStyle(element).fontSize, "
        "fontWeight: getComputedStyle(element).fontWeight})"
    )
    actual_size = float(default_font.get("fontSize", 0))
    if actual_size == 20 and computed == {"fontSize": "20px", "fontWeight": "400"}:
        raise EditorDefaultNumerationTypographyStageDefect(
            "Wiki NFR03 требует 10/Regular, но API хранит fontSize=20 и CSS "
            f"рендерит {computed}"
        )

    assert actual_size == 10
    assert computed == {"fontSize": "10px", "fontWeight": "400"}
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.story("NUM-EXPORT: PDF, PNG and PPTX exports retain numeration artifacts")
@pytest.mark.parametrize(
    ("export_label", "expected_suffix"),
    [("PDF", ".pdf"), ("PNG", ".zip"), ("PPTX", ".pptx")],
)
def test_editor_numeration_export_artifact_contract(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
    tmp_path,
    export_label: str,
    expected_suffix: str,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, 2, 2)
    _open_branding_numeration(authed_page)
    _enable_global_numeration(authed_page)
    _enable_title_numeration(authed_page)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda payload: (
            _find_branding_numeration(payload, scope="all") is not None
            and _numeration_settings(payload).get("isEnableTitle") is True
        ),
        description=f"нумерация сохранена перед экспортом {export_label}",
    )

    if export_label == "PDF":
        authed_page.evaluate(
            """() => {
                window.__qaPrintCalled = false;
                window.print = () => {
                    window.__qaPrintCalled = true;
                };
            }"""
        )

    authed_page.get_by_test_id("export-btn").click()
    export_action = authed_page.get_by_text(
        f"Сохранить {export_label}", exact=True
    )
    expect(export_action).to_be_visible(timeout=10_000)
    artifact_path = tmp_path / f"numeration-27788{expected_suffix}"

    if export_label == "PDF":
        export_action.click()
        authed_page.wait_for_function("() => window.__qaPrintCalled === true")
        print_slides = authed_page.locator("div.print #board[data-page-type='single']")
        expect(print_slides).to_have_count(3, timeout=20_000)
        for order in (1, 2, 3):
            expect(print_slides.nth(order - 1).locator("[data-branding-numeration]")).to_contain_text(
                str(order), timeout=10_000
            )
        authed_page.emulate_media(media="print")
        authed_page.pdf(
            path=artifact_path,
            print_background=True,
            prefer_css_page_size=True,
        )
        authed_page.evaluate(
            "() => window.dispatchEvent(new Event('afterprint'))"
        )
        authed_page.emulate_media(media="screen")
    else:
        with authed_page.expect_download(timeout=120_000) as download_info:
            export_action.click()
        download_info.value.save_as(artifact_path)

    assert artifact_path.stat().st_size > 100

    if export_label == "PDF":
        assert artifact_path.read_bytes().startswith(b"%PDF-")
    elif export_label == "PNG":
        with zipfile.ZipFile(artifact_path) as archive:
            image_names = sorted(
                name for name in archive.namelist() if name.lower().endswith(".png")
            )
            assert len(image_names) == 3
            for image_name in image_names:
                assert archive.read(image_name).startswith(b"\x89PNG\r\n\x1a\n")
    else:
        with zipfile.ZipFile(artifact_path) as archive:
            slide_names = sorted(
                name
                for name in archive.namelist()
                if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
            )
            assert len(slide_names) == 3
            slide_xml = b"".join(archive.read(name) for name in slide_names)
            assert b"slidenum" in slide_xml

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor branding")
@allure.label("source_task", "27788")
@allure.story("EDITOR-SLIDE-NUMERATION-TOOLTIPS: current copy is positioned below its trigger")
@pytest.mark.parametrize(
    ("switch_name", "trigger_selector", "tooltip_text"),
    [
        (
            "Показывать номер слайда",
            'button[role="switch"][aria-label="Показывать номер слайда"] + div [class*="tipTrigger"]',
            "Включите эту настройку, чтобы активировать нумерацию для ваших слайдов. "
            "Затем настройте отображение на титульном слайде (опция ниже). "
            "Выберите область применения — для текущего слайда или для всей презентации",
        ),
        (
            "Показывать номер слайда на титульном слайде",
            'button[role="switch"][aria-label^="Показывать номер слайда"]'
            '[aria-label*="титульном слайде"] + div [class*="tipTrigger"]',
            "Настройте отображение номера на титульном слайде. Эта опция работает только "
            "при включённой нумерации (переключатель выше)",
        ),
    ],
)
def test_editor_numeration_tooltip_is_below_trigger(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    switch_name: str,
    trigger_selector: str,
    tooltip_text: str,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _open_branding_numeration(authed_page)

    switch = authed_page.get_by_role("switch", name=switch_name, exact=True)
    expect(switch).to_be_visible(timeout=10_000)
    trigger = authed_page.locator(trigger_selector)
    expect(trigger).to_be_visible(timeout=10_000)
    trigger.hover()
    tooltip = authed_page.get_by_text(re.compile(re.escape(tooltip_text).replace(r"\ ", r"\s+")))
    expect(tooltip).to_be_visible(timeout=10_000)

    trigger_box = trigger.bounding_box()
    tooltip_box = tooltip.bounding_box()
    assert trigger_box and tooltip_box
    assert tooltip_box["y"] >= trigger_box["y"] + trigger_box["height"], (
        f"Tooltip {switch_name!r} расположен не снизу: trigger={trigger_box}, tooltip={tooltip_box}"
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor colors")
@allure.story("EDITOR-SHAPE-TRANSPARENCY-PERSISTENCE-001: fill, border and layer transparency persist independently")
def test_editor_shape_transparencies_are_independent_and_persisted(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    authed_page.locator(f'#editorLayer #item_parent[data-id="{SHAPE_ID}"]').click()
    _open_selected_item_side_menu(authed_page)

    _set_palette_transparency(authed_page, 1, "границы", "rgb(0, 91, 255)", 70)
    _set_palette_transparency(authed_page, 0, "заливки", "rgb(227, 242, 97)", 40)
    layer_section = authed_page.locator('[title="Прозрачность"]')
    layer_input = layer_section.locator('input[type="number"]')
    expect(layer_input).to_be_visible(timeout=10_000)
    layer_input.fill("20")
    layer_input.press("Enter")

    observed_alpha: dict[str, float] = {}

    def expected_alpha(payload: dict) -> bool:
        item = _find_item(payload)
        if item:
            observed_alpha.update(
                fill=float(item.get("backgroundColorOpacity", -1)),
                border=float(item.get("stroke", {}).get("opacity", -1)),
                layer=float(item.get("opacity", -1)),
            )
        return bool(
            item
            and math.isclose(float(item.get("backgroundColorOpacity", -1)), 0.6, abs_tol=0.03)
            and math.isclose(float(item.get("stroke", {}).get("opacity", -1)), 0.3, abs_tol=0.03)
            and math.isclose(float(item.get("opacity", -1)), 0.8, abs_tol=0.03)
        )

    try:
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            editor_release_candidate_presentation,
            expected_alpha,
            description="fill=0.6, border=0.3 и layer=0.8 сохранены независимо",
        )
    except AssertionError as exc:
        raise AssertionError(f"Сохранённые alpha не совпали с UI-действиями: {observed_alpha}") from exc
    authed_page.reload(wait_until="domcontentloaded")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        expected_alpha,
        description="три alpha пережили reload",
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor slide size")
@allure.story("EDITOR-SLIDE-FIT-ZERO-COORDINATE-001: square fit keeps left edge and centers vertically")
@pytest.mark.xfail(
    strict=True,
    reason="EDITOR-SLIDE-FIT-ZERO: stage сохраняет top=0 вместо принятого vertical offset",
    raises=EditorZeroCoordinateFitStageDefect,
)
def test_editor_slide_fit_centers_item_with_zero_coordinate(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    set_presentation_json(
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        _release_candidate_presentation_json(first_shape_top=0, first_shape_left=0),
    )
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _open_slide_size_modal(authed_page)
    _set_custom_slide_size(authed_page, "10", "10")
    authed_page.get_by_role("button", name="Уменьшить масштаб").click()

    expected_geometry = {
        SHAPE_ID: {"left": 0.0, "top": 165.375, "width": 126.0, "height": 70.875},
    }
    observed_payload: dict = {}

    def expected_fit_state(data: dict) -> bool:
        observed_payload.clear()
        observed_payload.update(data)
        return _all_slides_have_size(data, 756, 756) and _all_items_have_geometry(
            data,
            expected_geometry,
        )

    timeout_description = "left=0, top>0 и пропорциональная fit-геометрия сохранены"
    try:
        payload = wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            editor_release_candidate_presentation,
            expected_fit_state,
            description=timeout_description,
        )
    except AssertionError as exc:
        item = _find_item(observed_payload)
        if (
            str(exc) == f"Presentation JSON не достиг ожидаемого состояния: {timeout_description}"
            and _all_slides_have_size(observed_payload, 756, 756)
            and item is not None
            and math.isclose(float(item.get("left", -1)), 0.0, abs_tol=1.0)
            and math.isclose(float(item.get("top", -1)), 0.0, abs_tol=1.0)
            and math.isclose(float(item.get("width", -1)), 126.0, abs_tol=2.0)
            and math.isclose(float(item.get("height", -1)), 70.875, abs_tol=2.0)
        ):
            raise EditorZeroCoordinateFitStageDefect(
                "Stage сохранил left=0 и top=0 вместо принятого top>0"
            ) from exc
        raise

    item = _find_item(payload)
    assert item is not None
    assert math.isclose(float(item["left"]), 0.0, abs_tol=1.0)
    assert math.isclose(float(item["top"]), 165.375, abs_tol=2.0)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor slide size")
@allure.story("EDITOR-SLIDE-FIT-ALL-SLIDES-001: one fit action resizes and scales every slide")
def test_editor_slide_fit_applies_once_to_all_slides(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, slide_id=2, order=2)
    _open_slide_size_modal(authed_page)
    _set_custom_slide_size(authed_page, "10", "10")
    authed_page.get_by_role("button", name="Уменьшить масштаб").click()

    expected_geometry = {
        SHAPE_IDS[0]: {"left": 15.75, "top": 181.125, "width": 126.0, "height": 70.875},
        SHAPE_IDS[1]: {"left": 3.9375, "top": 169.3125, "width": 126.0, "height": 70.875},
        SHAPE_IDS[2]: {"left": 39.375, "top": 204.75, "width": 126.0, "height": 70.875},
    }
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda data: _all_slides_have_size(data, 756, 756)
        and _all_items_have_geometry(data, expected_geometry),
        description="размер 756x756 и fit-геометрия сохранены для всех слайдов",
    )
    for item_id, geometry in expected_geometry.items():
        item = _find_item(payload, item_id)
        assert item is not None
        for key, expected in geometry.items():
            assert math.isclose(float(item[key]), expected, abs_tol=2.0)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor slide size")
@allure.story("EDITOR-SLIDE-NO-SCALE-GEOMETRY-001: no-scale changes slide bounds without changing item geometry")
def test_editor_slide_no_scale_keeps_item_geometry(
    authed_page: Page,
    ui_base_url,
    editor_release_candidate_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_release_candidate_editor(
        authed_page,
        ui_base_url,
        editor_release_candidate_presentation,
    )
    _activate_slide(authed_page, slide_id=2, order=2)
    _open_slide_size_modal(authed_page)
    _set_custom_slide_size(authed_page, "10", "10")
    authed_page.get_by_role("button", name="Не изменять масштаб").click()

    expected_geometry = {
        SHAPE_IDS[0]: {"left": 40, "top": 40, "width": 320, "height": 180},
        SHAPE_IDS[1]: {"left": 10, "top": 10, "width": 320, "height": 180},
        SHAPE_IDS[2]: {"left": 100, "top": 100, "width": 320, "height": 180},
    }
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_release_candidate_presentation,
        lambda data: _all_slides_have_size(data, 756, 756)
        and _all_items_have_geometry(data, expected_geometry, tolerance=0.01),
        description="размер изменён для всех слайдов без изменения геометрии объектов",
    )
    for item_id, geometry in expected_geometry.items():
        item = _find_item(payload, item_id)
        assert item is not None
        assert {key: item[key] for key in geometry} == geometry
    assert_editor_health(authed_page, failures, console)
