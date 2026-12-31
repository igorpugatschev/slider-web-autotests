"""Регресс геометрии линий при непропорциональном resize общего выделения."""

from __future__ import annotations

import math

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)


LINE_IDS = (3101, 3102)


def _line_item(*, item_id: int, angle: float, left: float, top: float) -> dict:
    return {
        "id": item_id,
        "type": "shape",
        "shapeType": "line",
        "slideId": 1,
        "left": left,
        "top": top,
        "width": 240,
        "height": 12,
        "angle": angle,
        "transform": f"rotate({angle}deg)",
        "opacity": 1,
        "zIndex": item_id - 3100,
        "backgroundColor": "accent1",
        "backgroundImage": None,
        "isFilled": False,
        "isCropped": False,
        "cropTop": 0,
        "cropLeft": 0,
        "croppedWidth": None,
        "croppedHeight": None,
        "stroke": {"color": "accent2", "width": 8, "opacity": 1},
        "resize": {"sides": "all", "type": "ordinary"},
        "shadow": {"type": "none", "value": "unset", "opacity": 0.2},
        "gradient": {"isGradient": False},
        "borderGradient": {"isGradient": False},
        "offset": {},
        "options": [],
        "newItem": False,
        "isEditable": False,
        "parentId": None,
        "groupId": None,
    }


def _presentation_json(angles: list[float]) -> dict:
    items = [
        _line_item(item_id=LINE_IDS[0], angle=angles[0], left=180, top=180),
        _line_item(item_id=LINE_IDS[1], angle=angles[1], left=520, top=380),
    ]
    return {
        "title": "Editor group line resize QA",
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
        "slides": [{
            "id": 1,
            "order": 1,
            "items": items,
            "ref": None,
            "itemCount": len(items),
            "maxLayer": len(items),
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
            "isActive": True,
            "isSelected": True,
            "imageQuality": "sd",
        }],
        "maxId": LINE_IDS[-1],
        "slideMaxId": 1,
        "groupedItems": {},
        "scale": 0.44,
        "isTemplate": False,
        "templateList": "[]",
    }


@pytest.fixture
def editor_group_line_presentation(api_client, auth_token, request) -> int:
    angles = request.node.callspec.params["angles"]
    presentation_id = create_disposable_presentation(api_client, auth_token)
    set_presentation_json(api_client, auth_token, presentation_id, _presentation_json(angles))
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _line_items(payload: dict) -> list[dict]:
    by_id = {
        int(item["id"]): item
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
        if int(item.get("id", -1)) in LINE_IDS
    }
    return [by_id[item_id] for item_id in LINE_IDS if item_id in by_id]


def _line_angle_distance(left: float, right: float) -> float:
    """Вернуть минимальную разницу направлений прямой по модулю 180°."""
    delta = abs((left % 180) - (right % 180))
    return min(delta, 180 - delta)


def _select_lines(page: Page, selection_mode: str) -> None:
    lines = [
        page.locator(f'#editorLayer #item_parent[data-id="{item_id}"] svg')
        for item_id in LINE_IDS
    ]
    for line in lines:
        expect(line).to_be_visible(timeout=10_000)

    if selection_mode == "shift":
        lines[0].click()
        lines[1].click(modifiers=["Shift"])
        return

    boxes = [line.bounding_box() for line in lines]
    assert all(boxes), "Не удалось прочитать bounds линий для area selection"
    left = min(box["x"] for box in boxes if box) - 30
    top = min(box["y"] for box in boxes if box) - 30
    right = max(box["x"] + box["width"] for box in boxes if box) + 30
    bottom = max(box["y"] + box["height"] for box in boxes if box) + 30
    page.mouse.move(left, top)
    page.mouse.down()
    page.mouse.move(right, bottom, steps=12)
    page.mouse.up()


def _largest_group_top_handle_box(page: Page) -> dict:
    box = page.evaluate(
        """() => {
            const candidates = Array.from(
                document.querySelectorAll('[data-testid="ns-resize"]'),
            ).map((handle) => {
                const handleRect = handle.getBoundingClientRect();
                const selection = handle.closest('.selection');
                const selectionRect = selection?.getBoundingClientRect();
                return {
                    visible: handleRect.width > 0 && handleRect.height > 0,
                    area: selectionRect ? selectionRect.width * selectionRect.height : 0,
                    x: handleRect.x,
                    y: handleRect.y,
                    width: handleRect.width,
                    height: handleRect.height,
                    selection: selectionRect ? {
                        x: selectionRect.x,
                        y: selectionRect.y,
                        width: selectionRect.width,
                        height: selectionRect.height,
                    } : null,
                };
            }).filter((entry) => entry.visible);
            candidates.sort((a, b) => b.area - a.area);
            return candidates[0] || null;
        }"""
    )
    assert box, "Не найдена верхняя resize-ручка группового selection"
    return box


def _assert_group_selection_contains_lines(page: Page, handle_box: dict) -> None:
    selection = handle_box["selection"]
    assert selection, "Resize-ручка не связана с group selection"
    line_centers = page.evaluate(
        """(lineIds) => lineIds.map((itemId) => {
            const line = document.querySelector(
                `#editorLayer #item_parent[data-id="${itemId}"] svg`,
            );
            if (!line) return null;
            const rect = line.getBoundingClientRect();
            return {x: rect.x + rect.width / 2, y: rect.y + rect.height / 2};
        })""",
        LINE_IDS,
    )
    assert all(line_centers), "Не удалось прочитать центры обеих выбранных линий"
    padding = 8
    for center in line_centers:
        assert selection["x"] - padding <= center["x"] <= (
            selection["x"] + selection["width"] + padding
        )
        assert selection["y"] - padding <= center["y"] <= (
            selection["y"] + selection["height"] + padding
        )


@allure.feature("Editor shapes")
@allure.story("EDITOR-GROUP-LINE-RESIZE-001: масштабирование геометрии и сохранение после reload")
@pytest.mark.parametrize(
    ("selection_mode", "angles"),
    [
        ("shift", [0, 0]),
        ("area", [90, 90]),
        ("shift", [30, 30]),
        ("area", [15, 75]),
    ],
)
def test_editor_group_resize_scales_line_geometry(
    authed_page: Page,
    ui_base_url,
    editor_group_line_presentation,
    api_client,
    auth_token,
    selection_mode,
    angles,
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={editor_group_line_presentation}",
    )
    before = get_presentation_json(api_client, auth_token, editor_group_line_presentation)
    before_items = _line_items(before)
    assert len(before_items) == 2
    before_angles = [float(item["angle"]) for item in before_items]

    _select_lines(authed_page, selection_mode)
    handle = _largest_group_top_handle_box(authed_page)
    _assert_group_selection_contains_lines(authed_page, handle)
    before_selection = handle["selection"]
    x = handle["x"] + handle["width"] / 2
    y = handle["y"] + handle["height"] / 2
    authed_page.mouse.move(x, y)
    authed_page.mouse.down()
    authed_page.mouse.move(x, y - 80, steps=12)
    authed_page.mouse.up()

    def geometry_changed(payload: dict) -> bool:
        observed = _line_items(payload)
        return len(observed) == 2 and any(
            not math.isclose(float(after[key]), float(previous[key]), abs_tol=0.1)
            for previous, after in zip(before_items, observed, strict=True)
            for key in ("top", "height")
        )

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_group_line_presentation,
        geometry_changed,
        description="групповой resize линий сохранён",
    )
    saved_items = _line_items(saved)
    after_handle = _largest_group_top_handle_box(authed_page)
    _assert_group_selection_contains_lines(authed_page, after_handle)
    after_selection = after_handle["selection"]
    assert (
        not math.isclose(after_selection["y"], before_selection["y"], abs_tol=1)
        or not math.isclose(after_selection["height"], before_selection["height"], abs_tol=1)
    ), "Вертикальные bounds group selection не изменились после top resize"

    # Oracle v2: Shift-selection не включает proportional resize.
    # MS разрешает независимые Height/Width; угол вычислен геометрически.
    scale_x = after_selection["width"] / before_selection["width"]
    scale_y = after_selection["height"] / before_selection["height"]
    assert scale_x > 0 and scale_y > 0
    for before_angle, item in zip(before_angles, saved_items, strict=True):
        radians = math.radians(before_angle)
        expected_angle = math.degrees(math.atan2(
            scale_y * math.sin(radians), scale_x * math.cos(radians),
        ))
        assert _line_angle_distance(expected_angle, float(item["angle"])) <= 1, (
            f"Угол не соответствует масштабу рамки: expected={expected_angle}, "
            f"actual={item['angle']}, scale=({scale_x}, {scale_y})"
        )
        assert math.isfinite(float(item["width"])) and float(item["width"]) > 0

    authed_page.reload(wait_until="domcontentloaded")
    expect(
        authed_page.locator(f'#editorLayer #item_parent[data-id="{LINE_IDS[0]}"] svg')
    ).to_be_visible(timeout=10_000)
    reloaded = get_presentation_json(api_client, auth_token, editor_group_line_presentation)
    reloaded_items = _line_items(reloaded)
    assert len(reloaded_items) == len(saved_items) == 2
    for saved_item, reloaded_item in zip(saved_items, reloaded_items, strict=True):
        for key in ("left", "top", "width", "height", "angle"):
            assert math.isclose(
                float(saved_item[key]), float(reloaded_item[key]), abs_tol=0.1,
            ), f"Геометрия {key} изменилась после reload"
    assert_editor_health(authed_page, failures, console)
