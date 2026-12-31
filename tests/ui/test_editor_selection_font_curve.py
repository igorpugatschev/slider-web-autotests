"""UI coverage for selection geometry, shape fonts and curve resize behavior."""

from __future__ import annotations

import json
import math
from urllib.parse import urlsplit

import allure
import pytest
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    assert_presentation_moved_to_trash,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.helpers.presentation_fixtures import _shape_item
from tests.ui.helpers.selection_geometry import (
    _presentation_with,
    _mso_group,
    _project_simple_shape_geometry,
    _union_bounds,
    _expand_bounds,
    _extend_right_bottom,
    _assert_selection_edges_match,
    _match_selection_frame_multiset,
    _assert_geometry_unchanged,
    _assert_bottom_alignment_geometry,
)
from utils.test_layer_contracts import ExpectedStageDefect
from tests.ui.helpers.curve_resize_diagnostic import (
    CurvePersistenceMismatch,
    PageRequestListenerGuard,
    classify_curve_resize_immediate,
    classify_curve_resize_outcome,
    classify_curve_persistence_failure,
    cleanup_curve_resize_event_capture,
    collect_resize_handle_reachability,
    curve_resize_action_delivered,
    install_curve_resize_event_capture,
    presentation_set_request_response_status,
    presentation_set_request_signature,
    read_curve_resize_events,
    resize_handle_relative_position,
    select_reachable_resize_handle_point,
)


class EditorShapeFontApplicationStageDefect(ExpectedStageDefect):
    """Shape font family control is unavailable or does not persist on stage."""


class CurveHandleVisibilityStageDefect(ExpectedStageDefect):
    """BUG-EF-CURVE-HANDLE-VISIBILITY-001: accepted handle union is incomplete on stage."""


def _enforce_curve_handle_visibility_contract(
    *,
    entry_count: int,
    convergence_count: int,
    invisible_indexes: list[int],
    final_count: int,
    health_check,
) -> None:
    if entry_count == 0 or convergence_count == 0:
        raise AssertionError("Selection entry завершился без разрешённых resize handles")

    mismatches = []
    if convergence_count != 8:
        mismatches.append(f"terminal count={convergence_count}, expected=8")
    if invisible_indexes:
        mismatches.append(f"invisible indexes={invisible_indexes}")

    if final_count == 0:
        raise AssertionError("Resize handles исчезли после успешного входа в selection state")
    if final_count != 8:
        mismatches.append(f"final count={final_count}, expected=8")

    health_check()
    if mismatches:
        raise CurveHandleVisibilityStageDefect("; ".join(mismatches))


def _curve_item(
    *,
    item_id: int,
    shape_type: str,
    path_data: str,
    top: int,
    width: int = 260,
    height: int | None = None,
) -> dict:
    effective_height = height
    if effective_height is None:
        effective_height = 120 if shape_type == "curve" else 4
    return _shape_item(
        id=item_id,
        shapeType=shape_type,
        value="",
        text="",
        top=top,
        left=420,
        width=width,
        height=effective_height,
        zIndex=item_id,
        svgShapeData={
            "pathData": path_data,
            "figureType": "sharp",
            "width": width,
            "height": effective_height,
        },
    )


@pytest.fixture
def editor_interaction_presentation(request, api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    set_presentation_json(api_client, auth_token, presentation_id, request.param)
    yield presentation_id
    cleanup = delete_presentation(api_client, auth_token, presentation_id)
    if request.node.name.startswith(
        (
            "test_extending_group_selection_preserves_external_item_geometry",
            "test_bottom_alignment_preserves_unrelated_shape_geometry",
            "test_unclosed_curve_has_two_dimensional_resize_and_persists",
            "test_unclosed_curve_with_one_large_dimension_shows_all_resize_handles",
        )
    ):
        assert cleanup.status == "success", (
            f"Editor interaction cleanup требует успешный DELETE 200, получено {cleanup.status}"
        )
        assert_presentation_moved_to_trash(api_client, auth_token, presentation_id)


def _open_interaction_editor(page: Page, ui_base_url: str, presentation_id: int):
    failures, console = open_editor(
        page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
    )
    editor_layer = page.locator("#editorLayer")
    expect(editor_layer).to_have_count(1)
    expect(editor_layer).to_be_visible(timeout=10_000)
    return failures, console


def _item(page: Page, item_id: int):
    return page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')


def _current_board(page: Page):
    return page.locator('#editorLayer [data-cur-board="current"]')


def _top_level_item(page: Page, item_id: int):
    return _current_board(page).locator(f':scope > #item_parent[data-id="{item_id}"]')


def _assert_selection_fixture_dom_hierarchy(page: Page) -> None:
    board = _current_board(page)
    top_level_ids = set(
        board.locator(":scope > #item_parent[data-id]").evaluate_all(
            "nodes => nodes.map(node => node.dataset.id)"
        )
    )
    assert top_level_ids == {"2100", "2200"}, (
        f"Top-level fixture universe должен быть 2100+2200: {sorted(top_level_ids)}"
    )
    group = _top_level_item(page, 2100)
    nested_ids = set(
        group.locator(":scope #item_parent[data-id]").evaluate_all(
            "nodes => nodes.map(node => node.dataset.id)"
        )
    )
    assert nested_ids == {"2101", "2102"}
    for child_id in (2101, 2102):
        child = group.locator(f':scope #item_parent[data-id="{child_id}"]')
        expect(child).to_have_count(1)
        assert child.evaluate(
            "node => node.parentElement?.closest('#item_parent[data-id]')?.dataset.id"
        ) == "2100"
        expect(
            board.locator(f':scope > #item_parent[data-id="{child_id}"]')
        ).to_have_count(0)
    expect(
        _top_level_item(page, 2200).locator(":scope #item_parent[data-id]")
    ).to_have_count(0)


def _geometry(page: Page, item_id: int) -> dict[str, float]:
    box = _item(page, item_id).bounding_box()
    assert box, f"Не удалось определить геометрию объекта {item_id}"
    return box


def _top_level_geometry(page: Page, item_id: int) -> dict[str, float]:
    box = _top_level_item(page, item_id).bounding_box()
    assert box, f"Не удалось определить top-level геометрию объекта {item_id}"
    return box


def _simple_shape_projected_geometry(page: Page, item_id: int) -> dict[str, float]:
    board = _current_board(page)
    node = board.locator(
        f':scope > #item_parent[data-inboard="1"][data-id="{item_id}"]'
    )
    expect(node).to_have_count(1)
    expect(node).to_be_visible()
    contract = node.evaluate(
        """(node, itemId) => {
            const board = node.closest('[data-cur-board="current"]');
            const boardRect = board.getBoundingClientRect();
            const css = getComputedStyle(node);
            return {
                identity_count: board.querySelectorAll(
                    `#item_parent[data-inboard="1"][data-id="${itemId}"]`
                ).length,
                direct_parent: node.parentElement === board,
                visible: css.visibility !== 'hidden' && css.display !== 'none',
                inline_transform: node.style.transform,
                computed_transform: css.transform,
                css: {left: css.left, top: css.top, width: css.width, height: css.height},
                board_x: boardRect.x,
                board_y: boardRect.y,
                scale_x: boardRect.width / board.offsetWidth,
                scale_y: boardRect.height / board.offsetHeight,
                dpr: window.devicePixelRatio || 1,
            };
        }""",
        str(item_id),
    )
    return _project_simple_shape_geometry(contract)


def _simple_shape_logical_geometry(page: Page, item_id: int) -> dict[str, float]:
    node = _current_board(page).locator(
        f':scope > #item_parent[data-inboard="1"][data-id="{item_id}"]'
    )
    expect(node).to_have_count(1)
    expect(node).to_be_visible()
    css = node.evaluate(
        """node => {
            const style = getComputedStyle(node);
            return {left: style.left, top: style.top, width: style.width, height: style.height};
        }"""
    )
    geometry: dict[str, float] = {}
    for source, target in (("left", "x"), ("top", "y"), ("width", "width"), ("height", "height")):
        raw = css[source]
        assert isinstance(raw, str) and raw.endswith("px"), (
            f"Simple shape CSS {source} должен быть finite px: {raw!r}"
        )
        value = float(raw[:-2])
        assert math.isfinite(value), f"Simple shape CSS {source} не finite: {raw!r}"
        geometry[target] = value
    return geometry


def _simple_shape_screen_geometry(page: Page, item_id: int) -> dict[str, float]:
    node = _current_board(page).locator(
        f':scope > #item_parent[data-inboard="1"][data-id="{item_id}"]'
    )
    expect(node).to_have_count(1)
    expect(node).to_be_visible()
    contract = node.evaluate(
        """(node, itemId) => {
            const board = node.closest('[data-cur-board="current"]');
            const css = getComputedStyle(node);
            const rect = node.getBoundingClientRect();
            return {
                identity_count: board.querySelectorAll(
                    `#item_parent[data-inboard="1"][data-id="${itemId}"]`
                ).length,
                direct_parent: node.parentElement === board,
                visible: css.visibility !== 'hidden' && css.display !== 'none',
                inline_transform: node.style.transform,
                computed_transform: css.transform,
                rect: {x: rect.x, y: rect.y, width: rect.width, height: rect.height},
            };
        }""",
        str(item_id),
    )
    assert contract["identity_count"] == 1 and contract["direct_parent"] and contract["visible"]
    assert contract["inline_transform"] in ("", "rotate(0deg)")
    assert contract["computed_transform"] in ("none", "matrix(1, 0, 0, 1, 0, 0)")
    assert all(math.isfinite(float(value)) and float(value) > 0 for value in contract["rect"].values())
    return contract["rect"]


_MULTI_SELECTION_PADDING_PX = 10


def _visible_selection_bounds(page: Page) -> list[dict[str, float]]:
    return page.evaluate(
        """() => {
            const board = document.querySelector('#editorLayer [data-cur-board="current"]');
            if (!board) return [];
            const selectionLayer = Array.from(board.children).find(
                child => getComputedStyle(child).zIndex === '800',
            );
            if (!selectionLayer) return [];
            return Array.from(selectionLayer.querySelectorAll(':scope > .selection'))
                .map(selection => {
                    const rect = selection.getBoundingClientRect();
                    return {x: rect.x, y: rect.y, width: rect.width, height: rect.height};
                })
                .filter(rect => rect.width > 0 && rect.height > 0);
        }"""
    )


def _single_visible_selection_bounds(page: Page) -> dict[str, float]:
    candidates = _visible_selection_bounds(page)
    assert len(candidates) == 1, (
        "Editor selection layer должен содержать ровно одну видимую рамку, "
        f"получено {candidates}"
    )
    return candidates[0]


def _board_render_metrics(page: Page) -> dict[str, float]:
    metrics = _current_board(page).evaluate(
        """board => {
            const rect = board.getBoundingClientRect();
            return {
                scaleX: rect.width / board.offsetWidth,
                scaleY: rect.height / board.offsetHeight,
                dpr: window.devicePixelRatio || 1,
            };
        }"""
    )
    assert metrics["scaleX"] > 0 and metrics["scaleY"] > 0 and metrics["dpr"] > 0
    return metrics


def _click_empty_editor_point(page: Page, *excluded_boxes: dict[str, float]) -> None:
    board = page.locator('#editorLayer [data-cur-board="current"]')
    board_box = board.bounding_box()
    assert board_box, "Не удалось определить публичные границы current board"
    control_boxes = page.evaluate(
        """() => {
            const board = document.querySelector('#editorLayer [data-cur-board="current"]');
            const layer = board && Array.from(board.children).find(
                child => getComputedStyle(child).zIndex === '800',
            );
            if (!layer) return [];
            return Array.from(layer.querySelectorAll('.selection, [data-testid$="-resize"]'))
                .map(node => {
                    const r = node.getBoundingClientRect();
                    return {x:r.x, y:r.y, width:r.width, height:r.height};
                });
        }"""
    )
    exclusions = [*excluded_boxes, *control_boxes]
    point = None
    for y_offset in range(16, int(board_box["height"]), 16):
        for x_offset in range(16, int(board_box["width"]), 16):
            x = board_box["x"] + x_offset
            y = board_box["y"] + y_offset
            is_unoccupied = all(
                not (box["x"] <= x <= box["x"] + box["width"]
                     and box["y"] <= y <= box["y"] + box["height"])
                for box in exclusions
            )
            is_exact_board_background = page.evaluate(
                """({x, y}) => {
                    const board = document.querySelector(
                        '#editorLayer [data-cur-board="current"]'
                    );
                    return document.elementFromPoint(x, y) === board;
                }""",
                {"x": x, "y": y},
            )
            if is_unoccupied and is_exact_board_background:
                point = {"x": x_offset, "y": y_offset}
                break
        if point:
            break
    assert point, "На current board не найден собственный свободный background point"
    board.click(position=point, trial=True)
    board.click(position=point)


def _bottom_alignment_button(page: Page):
    alignment_left_path = (
        "M1 0.5C1.27614 0.5 1.5 0.723858 1.5 1V17C1.5 17.2761 "
        "1.27614 17.5 1 17.5C0.723858 17.5 0.5 17.2761 0.5 17V1C0.5 "
        "0.723858 0.723858 0.5 1 0.5Z"
    )
    opener = _current_board(page).locator(
        f'#editContent:has(> svg[viewBox="0 0 18 18"] > path[d="{alignment_left_path}"])'
    )
    expect(opener).to_have_count(1)
    expect(opener).to_be_visible()
    opener.click(trial=True)
    opener.click()
    bottom = page.get_by_title("Выровнять по нижнему краю", exact=True)
    expect(bottom).to_have_count(1)
    expect(bottom).to_be_visible()
    return bottom


def _click_shape_border(page: Page, item_id: int, *, modifiers: list[str] | None = None) -> None:
    item = _item(page, item_id)
    box = item.bounding_box()
    assert box, f"Не удалось определить координаты фигуры {item_id}"
    for modifier in modifiers or []:
        page.keyboard.down(modifier)
    page.mouse.click(box["x"] + box["width"] * 0.12, box["y"] + box["height"] * 0.12)
    for modifier in reversed(modifiers or []):
        page.keyboard.up(modifier)


def _persisted_item(payload: dict, item_id: int) -> dict | None:
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if int(item.get("id", -1)) == item_id:
                return item
    return None


@allure.feature("Editor selection")
@allure.story("EDITOR-SELECTION-GEOMETRY-001: extending selection does not move an external item")
@pytest.mark.parametrize(
    "editor_interaction_presentation",
    [_presentation_with(_mso_group(), _shape_item(id=2200, shapeType="circle", top=261, left=500))],
    indirect=True,
)
def test_extending_group_selection_preserves_external_item_geometry(
    authed_page: Page,
    ui_base_url,
    editor_interaction_presentation,
):
    failures, console = _open_interaction_editor(
        authed_page,
        ui_base_url,
        editor_interaction_presentation,
    )
    group = _top_level_item(authed_page, 2100)
    circle = _top_level_item(authed_page, 2200)
    expect(group).to_be_visible(timeout=10_000)
    expect(circle).to_be_visible(timeout=10_000)
    _assert_selection_fixture_dom_hierarchy(authed_page)

    group.click()
    group_before = _top_level_geometry(authed_page, 2100)
    circle_before = _top_level_geometry(authed_page, 2200)
    metrics = _board_render_metrics(authed_page)
    render_tolerance = 1 / metrics["dpr"]
    nested_child_bounds = [
        group.locator(f':scope #item_parent[data-id="{child_id}"]').bounding_box()
        for child_id in (2101, 2102)
    ]
    assert all(nested_child_bounds), "Не получены публичные bounds детей группы 2101/2102"
    child_union = _union_bounds(*nested_child_bounds)
    one_expected_bounds = _extend_right_bottom(
        child_union,
        right=2 * metrics["scaleX"],
        bottom=2 * metrics["scaleY"],
    )
    one_selected_bounds = _single_visible_selection_bounds(authed_page)
    _assert_selection_edges_match(
        one_selected_bounds,
        one_expected_bounds,
        tolerance=render_tolerance,
        diagnostics={
            "actual": one_selected_bounds,
            "expected": one_expected_bounds,
            "scaleX": metrics["scaleX"],
            "scaleY": metrics["scaleY"],
            "dpr": metrics["dpr"],
        },
    )
    _assert_selection_fixture_dom_hierarchy(authed_page)

    authed_page.keyboard.down("Shift")
    circle.click()
    authed_page.keyboard.up("Shift")
    group_after = _top_level_geometry(authed_page, 2100)
    circle_after = _top_level_geometry(authed_page, 2200)
    multi_selection_frames = _visible_selection_bounds(authed_page)
    multi_expected_bounds = _expand_bounds(
        _extend_right_bottom(
            _union_bounds(one_selected_bounds, circle_after),
            right=2 * metrics["scaleX"],
            bottom=2 * metrics["scaleY"],
        ),
        _MULTI_SELECTION_PADDING_PX,
    )
    matched_multi_frames = _match_selection_frame_multiset(
        multi_selection_frames,
        {
            "member_group_2100": one_selected_bounds,
            "member_circle_2200": circle_after,
            "outer_multi": multi_expected_bounds,
        },
        tolerance=render_tolerance,
        context={
            "scaleX": metrics["scaleX"],
            "scaleY": metrics["scaleY"],
            "dpr": metrics["dpr"],
        },
    )
    multi_selected_bounds = matched_multi_frames["outer_multi"]
    _assert_selection_fixture_dom_hierarchy(authed_page)

    for item_id, before, after in (
        (2100, group_before, group_after),
        (2200, circle_before, circle_after),
    ):
        _assert_geometry_unchanged(
            before,
            after,
            tolerance=render_tolerance,
            item_id=item_id,
        )

    _click_empty_editor_point(authed_page, group_after, circle_after, multi_selected_bounds)
    assert _visible_selection_bounds(authed_page) == [], (
        "Публичный клик по пустой области не очистил editor selection chrome"
    )
    _assert_selection_fixture_dom_hierarchy(authed_page)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor selection")
@allure.story("EF-SHAPE-ALIGN-BOUNDS-001: one bottom alignment preserves unrelated geometry")
@pytest.mark.parametrize(
    "editor_interaction_presentation",
    [
        _presentation_with(
            _shape_item(id=2500, shapeType="circle", top=220, left=180, width=120, height=80),
            _shape_item(id=2501, shapeType="circle", top=360, left=480, width=90, height=140),
            _shape_item(id=2599, shapeType="circle", top=700, left=900, width=160, height=110),
        )
    ],
    indirect=True,
)
def test_bottom_alignment_preserves_unrelated_shape_geometry(
    authed_page: Page,
    ui_base_url,
    editor_interaction_presentation,
):
    failures, console = _open_interaction_editor(
        authed_page, ui_base_url, editor_interaction_presentation
    )
    board = _current_board(authed_page)
    assert set(
        board.locator(":scope > #item_parent[data-id]").evaluate_all(
            "nodes => nodes.map(node => node.dataset.id)"
        )
    ) == {"2500", "2501", "2599"}
    metrics = _board_render_metrics(authed_page)
    tolerance = 1 / metrics["dpr"]
    before = {
        item_id: _simple_shape_logical_geometry(authed_page, item_id)
        for item_id in (2500, 2501, 2599)
    }
    before_screen = {
        item_id: _simple_shape_screen_geometry(authed_page, item_id)
        for item_id in (2500, 2501)
    }

    _top_level_item(authed_page, 2500).click()
    authed_page.keyboard.down("Shift")
    _top_level_item(authed_page, 2501).click()
    authed_page.keyboard.up("Shift")
    selected_before = _visible_selection_bounds(authed_page)
    outer_before = _expand_bounds(
        _extend_right_bottom(
            _union_bounds(before_screen[2500], before_screen[2501]),
            right=2 * metrics["scaleX"],
            bottom=2 * metrics["scaleY"],
        ),
        _MULTI_SELECTION_PADDING_PX,
    )
    _match_selection_frame_multiset(
        selected_before,
        {"target_2500": before_screen[2500], "target_2501": before_screen[2501], "outer": outer_before},
        tolerance=tolerance,
    )

    bottom = _bottom_alignment_button(authed_page)
    bottom.click(trial=True)
    bottom.click()
    after = {
        item_id: _simple_shape_logical_geometry(authed_page, item_id)
        for item_id in (2500, 2501, 2599)
    }
    after_screen = {
        item_id: _simple_shape_screen_geometry(authed_page, item_id)
        for item_id in (2500, 2501)
    }
    _assert_bottom_alignment_geometry(
        {item_id: before[item_id] for item_id in (2500, 2501)},
        {item_id: after[item_id] for item_id in (2500, 2501)},
        render_tolerance=tolerance,
    )
    assert abs(after[2501]["y"] - before[2501]["y"]) <= tolerance, (
        "Изначально нижний target 2501 не должен перемещаться"
    )
    assert after[2500]["y"] > before[2500]["y"] + tolerance, (
        "Верхний target 2500 должен сместиться вниз к pre-action bottom anchor"
    )
    _assert_geometry_unchanged(
        before[2599], after[2599], tolerance=tolerance, item_id=2599
    )
    selected_after = _visible_selection_bounds(authed_page)
    outer_after = _expand_bounds(
        _extend_right_bottom(
            _union_bounds(after_screen[2500], after_screen[2501]),
            right=2 * metrics["scaleX"],
            bottom=2 * metrics["scaleY"],
        ),
        _MULTI_SELECTION_PADDING_PX,
    )
    _match_selection_frame_multiset(
        selected_after,
        {"target_2500": after_screen[2500], "target_2501": after_screen[2501], "outer": outer_after},
        tolerance=tolerance,
    )
    assert set(
        board.locator(":scope > #item_parent[data-id]").evaluate_all(
            "nodes => nodes.map(node => node.dataset.id)"
        )
    ) == {"2500", "2501", "2599"}
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor shape fonts")
@allure.story("EDITOR-SHAPE-FONT-001: font family applies to shape text and persists")
@pytest.mark.xfail(
    strict=True,
    reason="EDITOR-SHAPE-FONT: семейство недоступно либо не сохраняется для фигуры с текстом",
    raises=EditorShapeFontApplicationStageDefect,
)
@pytest.mark.parametrize(
    "editor_interaction_presentation",
    [
        _presentation_with(
            _shape_item(id=2301, left=220, top=260, value="FIRST"),
            _shape_item(id=2302, left=760, top=260, value="SECOND"),
        )
    ],
    indirect=True,
)
def test_font_family_applies_to_shape_text_and_persists(
    authed_page: Page,
    ui_base_url,
    editor_interaction_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_interaction_editor(
        authed_page,
        ui_base_url,
        editor_interaction_presentation,
    )
    _click_shape_border(authed_page, 2301)

    settings_button = authed_page.locator('[class*="right_button"]').first
    expect(settings_button).to_be_visible(timeout=10_000)
    settings_button.click()
    font_section = authed_page.locator('[title="Шрифт"]')
    expect(font_section).to_be_visible(timeout=10_000)
    family_trigger = font_section.locator('[class*="selectTrigger"]').first
    expect(family_trigger).to_be_visible(timeout=10_000)
    try:
        expect(family_trigger).not_to_contain_text("...", timeout=20_000)
    except AssertionError as error:
        raise EditorShapeFontApplicationStageDefect(
            "Семейство шрифта осталось в состоянии '...' через 20 секунд"
        ) from error
    family_trigger.click()
    family_options = authed_page.locator('#dropdown-area span[title]')
    if family_options.count() == 0:
        trigger_texts = font_section.locator('[class*="selectTrigger"]').all_inner_texts()
        portal_count = authed_page.locator('[class*="dropdownPortal"]').count()
        raise AssertionError(
            "После клика список семейств шрифтов не открылся: "
            f"triggers={trigger_texts}, dropdown_portals={portal_count}"
        )
    expect(family_options.first).to_be_visible(timeout=10_000)
    available_families = [value.strip() for value in family_options.all_inner_texts() if value.strip()]
    target_family = next(
        (value for value in available_families if value != "Montserrat"),
        None,
    )
    assert target_family, f"В списке нет альтернативного шрифта: {available_families}"
    family_option = authed_page.get_by_title(target_family, exact=True).last
    family_option.click()

    def only_selected_shape_uses_target_font(payload: dict) -> bool:
        selected = _persisted_item(payload, 2301) or {}
        control = _persisted_item(payload, 2302) or {}
        return selected.get("fontFamily") == target_family and control.get("fontFamily") == "Montserrat"

    try:
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            editor_interaction_presentation,
            only_selected_shape_uses_target_font,
            description=f"{target_family} сохранён для выбранной фигуры и не затронул контрольную",
        )
    except AssertionError as error:
        observed = get_presentation_json(
            api_client,
            auth_token,
            editor_interaction_presentation,
        )
        selected = (_persisted_item(observed, 2301) or {}).get("fontFamily")
        control = (_persisted_item(observed, 2302) or {}).get("fontFamily")
        raise EditorShapeFontApplicationStageDefect(
            f"Шрифт не сохранился: selected={selected!r}, control={control!r}, expected={target_family!r}"
        ) from error
    authed_page.reload(wait_until="domcontentloaded")
    expect(_item(authed_page, 2301)).to_be_visible(timeout=10_000)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_interaction_presentation,
        only_selected_shape_uses_target_font,
        description=f"{target_family} сохранился после перезагрузки только у выбранной фигуры",
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor curves")
@allure.story("EDITOR-CURVE-RESIZE-001: unclosed curve has two-dimensional resize and persists")
@pytest.mark.parametrize(
    "editor_interaction_presentation",
    [
        _presentation_with(
            _curve_item(item_id=2401, shape_type="curve", path_data="M0,0L260,0L260,120", top=180),
        )
    ],
    indirect=True,
)
def test_unclosed_curve_has_two_dimensional_resize_and_persists(
    request,
    authed_page: Page,
    ui_base_url,
    editor_interaction_presentation,
    api_client,
    auth_token,
):
    expected_mutations: list[tuple[tuple[str, str, str, int], object]] = []
    unexpected_mutations: list[tuple[str, str, object]] = []

    def record_presentation_set(request) -> None:
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return
        path = urlsplit(request.url).path
        try:
            payload = request.post_data_json
        except Exception:
            payload = None
        signature = presentation_set_request_signature(
            request,
            presentation_id=editor_interaction_presentation,
        )
        if signature is not None:
            expected_mutations.append((signature, request))
            return
        if request.method == "POST" and path.endswith("/api/rest_presentation") and (
            not isinstance(payload, dict) or payload.get("mode") == "get"
        ):
            return
        unexpected_mutations.append((request.method, path, payload))

    request_listener = PageRequestListenerGuard(authed_page, record_presentation_set)
    request_listener.attach()
    request.addfinalizer(request_listener.detach)
    failures, console = _open_interaction_editor(
        authed_page,
        ui_base_url,
        editor_interaction_presentation,
    )
    curve = _item(authed_page, 2401)
    expect(curve).to_have_count(1)
    expect(curve).to_be_visible(timeout=10_000)
    curve.click()
    handle_count = 0
    for cursor in ("nwse-resize", "ns-resize", "nesw-resize", "ew-resize"):
        handles = authed_page.get_by_test_id(cursor)
        expect(handles).to_have_count(2, timeout=10_000)
        for handle in handles.all():
            expect(handle).to_be_visible(timeout=10_000)
            handle_count += 1
    assert handle_count == 8, f"Ожидалось восемь видимых resize handles, получено {handle_count}"

    before = _geometry(authed_page, 2401)
    before_payload = get_presentation_json(
        api_client,
        auth_token,
        editor_interaction_presentation,
    )
    before_item = _persisted_item(before_payload, 2401)
    assert before_item is not None
    before_model = {
        key: float(before_item[key])
        for key in ("left", "top", "width", "height")
    }
    allure.attach(
        curve.screenshot(),
        name="curve-before-resize",
        attachment_type=allure.attachment_type.PNG,
    )
    handle = authed_page.locator('[class*="resize_bottom_right"]')
    expect(handle).to_have_count(1)
    expect(handle).to_be_visible(timeout=10_000)
    reachability_before_scroll = collect_resize_handle_reachability(handle)
    allure.attach(
        json.dumps(reachability_before_scroll, ensure_ascii=False, sort_keys=True),
        name="curve-resize-handle-reachability-before-scroll",
        attachment_type=allure.attachment_type.JSON,
    )
    handle.scroll_into_view_if_needed(timeout=10_000)
    handle_box = handle.bounding_box()
    assert handle_box, "Не удалось определить координаты нижнего правого resize handle"
    reachability_after_scroll = collect_resize_handle_reachability(handle)
    allure.attach(
        json.dumps(reachability_after_scroll, ensure_ascii=False, sort_keys=True),
        name="curve-resize-handle-reachability-after-scroll",
        attachment_type=allure.attachment_type.JSON,
    )
    reachable_point = select_reachable_resize_handle_point(
        reachability_after_scroll,
        expected_test_id="nwse-resize",
    )
    assert reachable_point, (
        "Нижний правый resize handle недостижим для пользовательского ввода: "
        f"{reachability_after_scroll}"
    )
    start_x = reachable_point["x"]
    start_y = reachable_point["y"]
    trial_position = resize_handle_relative_position(
        point=reachable_point,
        bbox=handle_box,
    )
    hit_target = authed_page.evaluate(
        """({x, y}) => {
            const target = document.elementFromPoint(x, y);
            const handle = target?.closest('[data-testid]');
            return handle ? {
                testId: handle.getAttribute('data-testid'),
                className: String(handle.className),
            } : null;
        }""",
        {"x": start_x, "y": start_y},
    )
    assert hit_target and hit_target["testId"] == "nwse-resize", (
        f"Центр bottom-right handle не попал в публичный resize target: {hit_target}"
    )
    handle.click(position=trial_position, trial=True)
    authed_page.mouse.move(start_x, start_y)
    install_curve_resize_event_capture(authed_page)
    try:
        authed_page.mouse.down()
        authed_page.mouse.move(start_x + 70, start_y + 50, steps=10)
        authed_page.mouse.up()
        dom_settled = True
        try:
            authed_page.wait_for_function(
                """({itemId, width, height}) => {
                    const item = document.querySelector(`#editorLayer #item_parent[data-id="${itemId}"]`);
                    if (!item) return false;
                    const rect = item.getBoundingClientRect();
                    return rect.width > width && rect.height > height;
                }""",
                arg={"itemId": 2401, "width": before["width"], "height": before["height"]},
                timeout=10_000,
            )
        except PlaywrightTimeoutError:
            dom_settled = False
        resize_events = read_curve_resize_events(authed_page)
    finally:
        cleanup_curve_resize_event_capture(authed_page)
    try:
        after = _geometry(authed_page, 2401)
    except (AssertionError, KeyError, TypeError, ValueError) as error:
        pytest.fail(f"OUTCOME_UNKNOWN: immediate DOM evidence {type(error).__name__}")
    allure.attach(
        curve.screenshot(),
        name="curve-after-resize",
        attachment_type=allure.attachment_type.PNG,
    )
    diagnostic = {
        "hit_target": hit_target,
        "reachability": {
            "before_scroll": reachability_before_scroll,
            "after_scroll": reachability_after_scroll,
            "selected_point": reachable_point,
            "trial_position": trial_position,
        },
        "mouse": {
            "start": {"x": start_x, "y": start_y},
            "end": {"x": start_x + 70, "y": start_y + 50},
            "steps": 10,
            "events": resize_events,
        },
        "dom": {"settled": dom_settled, "before": before, "after": after},
        "model": {"before": before_model, "after": "ASYNC_NOT_CHECKED"},
        "mutation_ledger": {
            "expected_count": len(expected_mutations),
            "response_status": "PENDING_TERMINAL_READ",
            "unexpected_count": len(unexpected_mutations),
        },
    }
    allure.attach(
        json.dumps(diagnostic, ensure_ascii=False, sort_keys=True),
        name="curve-resize-diagnostic",
        attachment_type=allure.attachment_type.JSON,
    )

    action_delivered = curve_resize_action_delivered(
        resize_events,
        start_x=start_x,
        start_y=start_y,
        end_x=start_x + 70,
        end_y=start_y + 50,
    )
    dom_changed = after["width"] > before["width"] and after["height"] > before["height"]
    preliminary_outcome = classify_curve_resize_immediate(
        action_delivered=action_delivered,
        dom_changed=dom_changed,
        unexpected_mutations=bool(unexpected_mutations),
    )
    if unexpected_mutations:
        pytest.fail(f"OUTCOME_UNKNOWN: {diagnostic}")
    if preliminary_outcome != "OBSERVED_GREEN":
        pytest.fail(f"{preliminary_outcome}: {diagnostic}")

    def curve_grew_in_two_dimensions(payload: dict) -> bool:
        item = _persisted_item(payload, 2401) or {}
        return (
            float(item.get("width", 0)) > 260
            and float(item.get("height", 0)) > 120
        )

    try:
        persistence_deadline = authed_page.evaluate("() => Date.now() + 15000")
        first_persisted = None
        while authed_page.evaluate("deadline => Date.now() < deadline", persistence_deadline):
            observed_payload = get_presentation_json(
                api_client,
                auth_token,
                editor_interaction_presentation,
            )
            if curve_grew_in_two_dimensions(observed_payload):
                first_persisted = observed_payload
                break
            authed_page.wait_for_timeout(250)
        if first_persisted is None:
            raise CurvePersistenceMismatch(
                "persisted geometry не достигла двухмерного роста за 15 секунд"
            )
        first_item = _persisted_item(first_persisted, 2401)
        if first_item is None:
            raise CurvePersistenceMismatch("persisted item 2401 отсутствует")
        persisted_geometry = {
            key: float(first_item[key])
            for key in ("left", "top", "width", "height")
        }
        if persisted_geometry["width"] <= 260 or persisted_geometry["height"] <= 120:
            raise CurvePersistenceMismatch(f"persisted geometry не выросла: {persisted_geometry}")
        if unexpected_mutations:
            raise CurvePersistenceMismatch(f"unexpected mutations: {unexpected_mutations}")
        if len(expected_mutations) != 1:
            raise CurvePersistenceMismatch(
                f"presentation set count={len(expected_mutations)}, expected=1"
            )
        expected_signature, expected_request = expected_mutations[0]
        response_status = presentation_set_request_response_status(
            expected_request,
            presentation_id=editor_interaction_presentation,
        )
        if response_status != 200:
            raise CurvePersistenceMismatch(
                f"mutation response for {expected_signature}={response_status}"
            )

        request_listener.detach()
        frozen_unexpected_mutations = tuple(unexpected_mutations)

        authed_page.reload(wait_until="domcontentloaded")
        reloaded_curve = _item(authed_page, 2401)
        expect(reloaded_curve).to_have_count(1)
        expect(reloaded_curve).to_be_visible(timeout=10_000)
        second_persisted = get_presentation_json(
            api_client,
            auth_token,
            editor_interaction_presentation,
        )
        second_item = _persisted_item(second_persisted, 2401)
        if second_item is None:
            raise CurvePersistenceMismatch("reloaded item 2401 отсутствует")
        reloaded_geometry = {
            key: float(second_item[key])
            for key in ("left", "top", "width", "height")
        }
        if reloaded_geometry != persisted_geometry:
            raise CurvePersistenceMismatch(
                f"readback drift: {persisted_geometry} -> {reloaded_geometry}"
            )
    except CurvePersistenceMismatch:
        outcome = classify_curve_persistence_failure(
            dom_changed=dom_changed,
            factual_mismatch=True,
        )
        pytest.fail(f"{outcome}: {diagnostic}")
    except (AssertionError, KeyError, TypeError, ValueError):
        outcome = classify_curve_persistence_failure(
            dom_changed=dom_changed,
            factual_mismatch=False,
        )
        pytest.fail(f"{outcome}: {diagnostic}")
    except Exception as error:
        pytest.fail(f"OUTCOME_UNKNOWN: {type(error).__name__}: {diagnostic}")
    observed_outcome = classify_curve_resize_outcome(
        action_delivered=action_delivered,
        dom_changed=dom_changed,
        model_changed=True,
        persistence="PASSED",
        unexpected_mutations=bool(frozen_unexpected_mutations),
    )
    assert observed_outcome == "OBSERVED_GREEN"
    allure.attach(
        observed_outcome,
        name="curve-resize-outcome",
        attachment_type=allure.attachment_type.TEXT,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor curves")
@allure.story("EDITOR-CURVE-HANDLES-001: one large dimension shows all resize handles")
@pytest.mark.xfail(
    strict=True,
    raises=CurveHandleVisibilityStageDefect,
    reason="BUG-EF-CURVE-HANDLE-VISIBILITY-001",
)
@pytest.mark.parametrize(
    "editor_interaction_presentation",
    [
        _presentation_with(
            _curve_item(
                item_id=2411,
                shape_type="curve",
                path_data="M0,0L40,0L40,20",
                top=180,
                width=40,
                height=20,
            ),
        )
    ],
    indirect=True,
)
def test_unclosed_curve_with_one_large_dimension_shows_all_resize_handles(
    authed_page: Page,
    ui_base_url,
    editor_interaction_presentation,
):
    failures, console = _open_interaction_editor(
        authed_page,
        ui_base_url,
        editor_interaction_presentation,
    )
    curve = _item(authed_page, 2411)
    expect(curve).to_have_count(1)
    expect(curve).to_be_visible(timeout=10_000)

    observed_geometry = curve.bounding_box()
    assert observed_geometry, "Не удалось определить геометрию незамкнутой кривой"
    assert observed_geometry["width"] > 30
    assert observed_geometry["height"] < 30

    curve.click()
    resize_handles = authed_page.locator(
        ', '.join(
            f'[data-testid="{test_id}"]'
            for test_id in ("nwse-resize", "ns-resize", "nesw-resize", "ew-resize")
        )
    )
    try:
        expect(resize_handles).not_to_have_count(0, timeout=10_000)
    except AssertionError:
        if resize_handles.count() == 0:
            raise AssertionError(
                "Selection entry не создал ни одного разрешённого resize handle"
            )
        raise
    entry_count = resize_handles.count()

    try:
        expect(resize_handles).to_have_count(8, timeout=10_000)
    except AssertionError:
        convergence_count = resize_handles.count()
        if convergence_count == 0:
            raise AssertionError(
                "Resize handles исчезли во время ожидания полной selection overlay"
            )
    else:
        convergence_count = resize_handles.count()

    invisible_indexes = []
    if convergence_count == 8:
        for index, handle in enumerate(resize_handles.all()):
            try:
                expect(handle).to_be_visible(timeout=10_000)
            except AssertionError:
                invisible_indexes.append(index)

    _enforce_curve_handle_visibility_contract(
        entry_count=entry_count,
        convergence_count=convergence_count,
        invisible_indexes=invisible_indexes,
        final_count=resize_handles.count(),
        health_check=lambda: assert_editor_health(authed_page, failures, console),
    )
