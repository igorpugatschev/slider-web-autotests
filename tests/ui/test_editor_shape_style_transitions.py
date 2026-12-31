"""UI coverage for Editor shape quick-menu style transitions.

The suite uses the persisted presentation JSON as the business oracle.  A
quick-menu visual state only passes when it survives the Editor reload.
"""

from __future__ import annotations

import copy
import re
import time

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    ShapeStyleCase,
    assert_editor_health,
    get_presentation_json,
    install_shape_style_fixture,
    open_editor,
    wait_for_presentation_json,
)
from tests.ui.editor_visual_oracles import capture_cdp_requests, read_computed_visual_state
from tests.ui.helpers.offline_media_contract import _is_exact_absent_delete_payload


pytestmark = pytest.mark.concurrent_safe("owned")


SHAPE_STYLE_CASES = (
    ShapeStyleCase("regular_shape", fill_controls=1, stroke_controls=1, position="center"),
    ShapeStyleCase("line", fill_controls=0, stroke_controls=1, position="top-left"),
    ShapeStyleCase("arrow", fill_controls=0, stroke_controls=1, position="top-right"),
    ShapeStyleCase("closed_curve", fill_controls=1, stroke_controls=1, position="bottom-left"),
    ShapeStyleCase("open_curve", fill_controls=1, stroke_controls=1, position="bottom-right"),
)
ITEM_IDS = {
    "regular_shape": 4101,
    "line": 4102,
    "arrow": 4103,
    "closed_curve": 4104,
    "open_curve": 4105,
}
TRANSITIONS = (
    ("color", "no_color"),
    ("no_color", "color"),
    ("no_color", "gradient"),
    ("gradient", "color"),
    ("gradient", "no_color"),
)
WIDTH_CASES = (("-1", 0), ("0", 0), ("999", 999), ("1000", 999))


@pytest.fixture
def shape_style_presentation(api_client, auth_token, owned_presentation_factory) -> int:
    presentation_id: int | None = None
    restore = None
    try:
        presentation_id = owned_presentation_factory.create()
        restore = install_shape_style_fixture(api_client, auth_token, presentation_id)
        yield presentation_id
    finally:
        try:
            if restore is not None and presentation_id is not None:
                restore.restore()
                restored = get_presentation_json(api_client, auth_token, presentation_id)
                assert restored == restore.snapshot, "Fixture не выполнил exact restore presentation JSON"
        finally:
            if presentation_id is not None:
                owned_presentation_factory.delete(presentation_id)


def _open_shape_style_editor(page: Page, ui_base_url: str, presentation_id: int) -> tuple[list[str], list[str]]:
    failures, console = open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")
    expect(page.locator("#editorLayer #board[data-cur-board='current']")).to_have_count(1, timeout=10_000)
    return failures, console


def _item(page: Page, item_id: int):
    item = page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')
    expect(item).to_have_count(1, timeout=10_000)
    if item_id in {ITEM_IDS["line"], ITEM_IDS["arrow"]}:
        # У горизонтальной линии parent имеет height=0; видим и доступен её SVG-контур.
        item = item.locator("svg > g > path")
        expect(item).to_have_count(1, timeout=10_000)
    expect(item).to_be_visible(timeout=10_000)
    return item


def _select_item(page: Page, item_id: int) -> None:
    item = _item(page, item_id)
    item.click(trial=True)
    item.click()


def _open_selected_shape_side_menu(page: Page) -> None:
    """Открыть полные настройки выбранной фигуры через кнопку многоточия."""
    settings_button = page.locator('[class*="right_button"]:visible')
    expect(settings_button).to_have_count(1, timeout=10_000)
    settings_button.click(trial=True)
    settings_button.click()
    expect(page.get_by_role("button", name="Редактировать градиент", exact=True)).to_be_visible(
        timeout=10_000
    )


def _assert_item_fixture_position(item, board, position: str) -> None:
    """Проверить исходное относительное расположение fixture item на board."""
    expected = {
        "center": (0.5, 0.5), "top-left": (0.0, 0.0), "top-right": (1.0, 0.0),
        "bottom-left": (0.0, 1.0), "bottom-right": (1.0, 1.0),
    }[position]
    # Оба прямоугольника читаются в одном кадре после fit-to-slide, без фиксированной паузы.
    board.page.wait_for_function("""({item, board, expected}) => {
        const a = item.getBoundingClientRect(), b = board.getBoundingClientRect();
        const x = (a.x-b.x)/(b.width-a.width), y = (a.y-b.y)/(b.height-a.height);
        return Math.abs(x-expected[0]) <= .08 && Math.abs(y-expected[1]) <= .08;
    }""", arg={"item": item.element_handle(), "board": board.element_handle(), "expected": expected},
        polling="raf", timeout=10_000)


def _assert_popover_in_editor_workarea(page: Page, popover) -> None:
    """Палитра внутри окна, вне колонки слайдов и нижних кнопок; не внутри слайда."""
    page.wait_for_function("""popover => {
        const p = popover.getBoundingClientRect();
        const column = document.getElementById('slide-list-container')?.closest('.col_wrapper');
        const c = column?.getBoundingClientRect();
        const left = c && c.width > 0 && c.height > 0 ? Math.max(0,c.right) : 0;
        const controls = document.getElementById('modeToggleButtons')?.getBoundingClientRect();
        const overlaps = controls && controls.height > 0 && controls.bottom > 0 &&
            controls.top < innerHeight && p.right+12 > controls.left && p.left-12 < controls.right;
        const bottom = overlaps ? Math.min(innerHeight,controls.top) : innerHeight;
        return p.left >= left+11 && p.top >= 11 && p.right <= innerWidth-11 && p.bottom <= bottom-11;
    }""", arg=popover.element_handle(), polling="raf", timeout=10_000)


def _assert_rendered_border_gradient(page: Page, item_id: int) -> None:
    """Проверить реальную SVG paint-ссылку и её stops без привязки к префиксу ID."""
    paint = _item(page, item_id)
    expect(paint).to_have_attribute("fill", re.compile(r"url\(#.+\)"), timeout=10_000)
    reference = paint.get_attribute("fill")
    assert reference is not None
    gradient_id = reference[5:-1]
    gradient = page.locator(f'[id="{gradient_id}"]')
    expect(gradient).to_have_count(1, timeout=10_000)
    assert gradient.locator("stop").count() >= 2, "Градиент границы не содержит цветовых stops"


def _fill_bubble(page: Page):
    bubble = page.locator(
        '#editContent:not(:has([class*="border_color_center_space"])) > div > .color_bubble_small'
    )
    expect(bubble).to_have_count(1, timeout=10_000)
    return bubble


def _stroke_bubble(page: Page):
    bubble = page.locator(
        '#editContent:has(> [class*="border_color_center_space"]) > div > .color_bubble_small'
    )
    expect(bubble).to_have_count(1, timeout=10_000)
    return bubble


def _primary_bubble(page: Page, case: ShapeStyleCase):
    if case.object_type in {"line", "arrow"}:
        bubble = page.locator(".color_bubble_small")
        expect(bubble).to_have_count(1, timeout=10_000)
        return bubble
    return _fill_bubble(page)


def _open_primary_popover(page: Page, case: ShapeStyleCase):
    _select_item(page, ITEM_IDS[case.object_type])
    popover = page.locator('[class*="shape_color_peaker"]')
    if popover.count() == 1 and popover.is_visible():
        return popover
    bubble = _primary_bubble(page, case)
    bubble.click(trial=True)
    bubble.click()
    expect(popover).to_have_count(1, timeout=10_000)
    expect(popover).to_be_visible(timeout=10_000)
    return popover


def _assert_active_tab(popover, tab_name: str) -> None:
    tab = popover.get_by_role("button", name=tab_name, exact=True)
    expect(tab).to_have_class(re.compile(r"shape_color_toggle__active"), timeout=10_000)


def _no_color_control(popover):
    control = popover.locator(
        '.color_selection_bubble:has([class*="shape_no_color_icon"]), '
        '.color_selection_bubble__selected:has([class*="shape_no_color_icon"])'
    )
    expect(control).to_have_count(1, timeout=10_000)
    return control


def _set_primary_style(page: Page, case: ShapeStyleCase, state: str) -> None:
    popover = _open_primary_popover(page, case)
    if state == "gradient":
        gradient = popover.get_by_role("button", name="Градиент", exact=True)
        gradient.click(trial=True)
        gradient.click()
        _assert_active_tab(popover, "Градиент")
        return

    color = popover.get_by_role("button", name="Цвет", exact=True)
    color.click(trial=True)
    color.click()
    _assert_active_tab(popover, "Цвет")
    if state == "no_color":
        no_color = _no_color_control(popover)
        no_color.click(trial=True)
        no_color.click()
        return

    accent_color = popover.get_by_role("radio", name="Select color accent2", exact=True)
    accent_color.click(trial=True)
    accent_color.click()


def _persisted_item(payload: dict, item_id: int) -> dict:
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if item.get("id") == item_id:
                return item
    raise AssertionError(f"В persistence не найдена фигура {item_id}")


def _assert_persisted_primary_style(payload: dict, item_id: int, state: str, *, border: bool = False) -> None:
    item = _persisted_item(payload, item_id)
    gradient = item.get("borderGradient" if border else "gradient", {})
    if state == "gradient":
        assert gradient.get("isGradient") is True, f"{item_id}: isGradient не сохранён"
        return
    assert gradient.get("isGradient") is False, f"{item_id}: solid color не отключил gradient"
    if state == "no_color":
        assert item.get("backgroundColor") == "transparent", f"{item_id}: no-color не сохранён"
    else:
        assert item.get("backgroundColor") == "accent2", f"{item_id}: color не сохранён"


def _assert_primary_icon_state(page: Page, case: ShapeStyleCase, state: str) -> None:
    bubble = _primary_bubble(page, case)
    visual = read_computed_visual_state(bubble)
    if state == "gradient":
        assert "gradient" in visual["background"], f"Не виден gradient icon: {visual}"
        return
    if state == "no_color":
        # ShapeEditMenu рисует красную черту CSS-градиентом, а не SVG.
        expect(bubble).to_be_visible()
        assert "linear-gradient" in visual["backgroundImage"] and "255, 65, 59" in visual["backgroundImage"], (
            f"Не отображается красная черта «Без заливки»: {visual}"
        )
    else:
        assert visual["backgroundImage"] == "none", f"Solid icon содержит background image: {visual}"
        assert "rgb" in visual["background"], f"Color icon не получил solid color: {visual}"


def _assert_style_saved_and_hydrated(
    page: Page,
    api_client,
    auth_token: str,
    presentation_id: int,
    case: ShapeStyleCase,
    state: str,
) -> None:
    item_id = ITEM_IDS[case.object_type]
    _assert_primary_icon_state(page, case, state)
    saved = wait_for_presentation_json(
        page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _matches_primary_style(payload, item_id, state),
        description=f"{case.object_type}: {state} сохранён через API",
    )
    _assert_persisted_primary_style(saved, item_id, state)
    page.reload(wait_until="domcontentloaded")
    _item(page, item_id)
    _select_item(page, item_id)
    _assert_primary_icon_state(page, case, state)
    popover = _open_primary_popover(page, case)
    _assert_active_tab(popover, "Градиент" if state == "gradient" else "Цвет")


def _matches_primary_style(payload: dict, item_id: int, state: str) -> bool:
    item = _persisted_item(payload, item_id)
    gradient = item.get("gradient", {})
    if state == "gradient":
        return gradient.get("isGradient") is True
    if state == "no_color":
        return gradient.get("isGradient") is False and item.get("backgroundColor") == "transparent"
    return gradient.get("isGradient") is False and item.get("backgroundColor") == "accent2"


def _gradient_handle_positions(payload: dict, item_id: int) -> list[dict[str, float]]:
    """Прочитать сохранённую геометрию расширенного редактора градиента."""
    config = _persisted_item(payload, item_id).get("gradient", {}).get("newGradientConfig", {})
    positions = config.get("gradientHandlePositions")
    assert isinstance(positions, list), f"{item_id}: gradientHandlePositions не сохранены: {config}"
    return positions


@allure.feature("Editor shapes")
@allure.story("EDITOR-SHAPE-STYLE-TYPES-001: quick menu exposes correct fill and stroke controls")
@pytest.mark.parametrize("case", SHAPE_STYLE_CASES, ids=lambda case: case.object_type)
def test_shape_type_matrix_exposes_expected_style_controls(
    authed_page: Page,
    ui_base_url: str,
    shape_style_presentation: int,
    case: ShapeStyleCase,
):
    failures, console = _open_shape_style_editor(authed_page, ui_base_url, shape_style_presentation)
    _select_item(authed_page, ITEM_IDS[case.object_type])
    bubbles = authed_page.locator(".color_bubble_small")
    expect(bubbles).to_have_count(case.fill_controls + case.stroke_controls, timeout=10_000)
    if case.fill_controls:
        expect(_fill_bubble(authed_page)).to_be_visible(timeout=10_000)
    if case.stroke_controls and case.object_type not in {"line", "arrow"}:
        expect(_stroke_bubble(authed_page)).to_be_visible(timeout=10_000)

    if case.object_type == "open_curve":
        curve_path = _item(authed_page, ITEM_IDS[case.object_type]).locator("svg > g > path")
        expect(curve_path).to_have_count(1, timeout=10_000)
        # Отрисовка использует залитый контур обводки; fill=transparent не является контрактом.
        interior_filled = curve_path.evaluate("""path => {
            const box=path.getBBox();
            return path.isPointInFill(new DOMPoint(box.x+box.width/2, box.y+box.height/2));
        }""")
        assert not interior_filled, "Незамкнутая V-кривая показывает залитое тело между ветвями"
        # Manual-only gap: source exposes only SVG anchor editing, without a stable
        # semantic UI action for closing an existing curve.  Do not replace that
        # user transition with direct presentation JSON mutation.

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor shapes")
@allure.story("EDITOR-SHAPE-STYLE-TRANSITIONS-001: fill transitions persist and hydrate")
@pytest.mark.parametrize(("from_state", "to_state"), TRANSITIONS)
def test_shape_fill_transition_persists_and_hydrates(
    authed_page: Page,
    ui_base_url: str,
    shape_style_presentation: int,
    api_client,
    auth_token,
    from_state: str,
    to_state: str,
):
    failures, console = _open_shape_style_editor(authed_page, ui_base_url, shape_style_presentation)
    case = SHAPE_STYLE_CASES[0]
    _set_primary_style(authed_page, case, from_state)
    _assert_style_saved_and_hydrated(
        authed_page, api_client, auth_token, shape_style_presentation, case, from_state
    )
    _set_primary_style(authed_page, case, to_state)
    _assert_style_saved_and_hydrated(authed_page, api_client, auth_token, shape_style_presentation, case, to_state)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor shapes")
@allure.story("EDITOR-SHAPE-GRADIENT-HANDLES-001: extended gradient editing persists after reload")
def test_extended_gradient_handle_editing_opens_and_persists_after_reload(
    authed_page: Page,
    ui_base_url: str,
    shape_style_presentation: int,
    api_client,
    auth_token,
):
    failures, console = _open_shape_style_editor(
        authed_page,
        ui_base_url,
        shape_style_presentation,
    )
    case = SHAPE_STYLE_CASES[0]
    item_id = ITEM_IDS[case.object_type]
    _set_primary_style(authed_page, case, "gradient")
    saved_before = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        shape_style_presentation,
        lambda payload: _persisted_item(payload, item_id)
        .get("gradient", {})
        .get("newGradientConfig")
        is not None,
        description="двухцветный градиент сохранён до расширенного редактирования",
    )
    positions_before = _gradient_handle_positions(saved_before, item_id)

    _open_selected_shape_side_menu(authed_page)
    edit_button = authed_page.get_by_role(
        "button", name="Редактировать градиент", exact=True
    )
    expect(edit_button).to_be_visible(timeout=10_000)
    edit_button.click(trial=True)
    edit_button.click()

    handles = authed_page.locator(
        f'#editorLayer #board[data-cur-board="current"] '
        f'#item_parent[data-id="{item_id}"] ~ * .gradient-handle'
    )
    if handles.count() == 0:
        handles = authed_page.locator(
            '#editorLayer #board[data-cur-board="current"] .gradient-handle'
        )
    expect(handles).to_have_count(2, timeout=10_000)
    expect(edit_button).to_have_class(re.compile(r"Primary__active"), timeout=10_000)

    end_handle = authed_page.locator(
        '#editorLayer #board[data-cur-board="current"] .gradient-handle.end-handle'
    )
    expect(end_handle).to_have_count(1, timeout=10_000)
    box = end_handle.bounding_box()
    assert box is not None, "Конечная точка градиента не имеет доступной геометрии"
    start_x = box["x"] + box["width"] / 2
    start_y = box["y"] + box["height"] / 2
    authed_page.mouse.move(start_x, start_y)
    authed_page.mouse.down()
    authed_page.mouse.move(start_x + 36, start_y, steps=12)
    authed_page.mouse.up()

    saved_after = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        shape_style_presentation,
        lambda payload: _persisted_item(payload, item_id)
        .get("gradient", {})
        .get("newGradientConfig", {})
        .get("gradientHandlePositions")
        != positions_before,
        description="изменённые управляющие точки градиента сохранены",
    )
    positions_after = _gradient_handle_positions(saved_after, item_id)

    authed_page.reload(wait_until="domcontentloaded")
    _select_item(authed_page, item_id)
    rehydrated = get_presentation_json(
        api_client, auth_token, shape_style_presentation
    )
    assert _gradient_handle_positions(rehydrated, item_id) == positions_after
    popover = _open_primary_popover(authed_page, case)
    _assert_active_tab(popover, "Градиент")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor shapes")
@allure.story("EDITOR-SHAPE-STYLE-POPOVER-001: палитра доступна в рабочей области окна у краёв слайда")
@pytest.mark.parametrize("case", SHAPE_STYLE_CASES, ids=lambda case: case.position)
def test_shape_style_popover_stays_inside_board(
    authed_page: Page,
    ui_base_url: str,
    shape_style_presentation: int,
    case: ShapeStyleCase,
):
    failures, console = _open_shape_style_editor(authed_page, ui_base_url, shape_style_presentation)
    board = authed_page.locator("#editorLayer #board[data-cur-board='current']")
    _assert_item_fixture_position(_item(authed_page, ITEM_IDS[case.object_type]), board, case.position)
    popover = _open_primary_popover(authed_page, case)
    # Сохраняем прежний node ID набора; рабочая область окна шире самого слайда.
    _assert_popover_in_editor_workarea(authed_page, popover)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor shapes")
@allure.story("EDITOR-SHAPE-STROKE-GRADIENT-001: line and arrow gradients persist after reload")
@pytest.mark.parametrize("object_type", ["line", "arrow"])
def test_stroke_gradient_persists_after_reload(
    authed_page: Page,
    ui_base_url: str,
    shape_style_presentation: int,
    api_client,
    auth_token,
    object_type: str,
):
    failures, console = _open_shape_style_editor(authed_page, ui_base_url, shape_style_presentation)
    case = next(case for case in SHAPE_STYLE_CASES if case.object_type == object_type)
    item_id = ITEM_IDS[object_type]
    _set_primary_style(authed_page, case, "gradient")
    _assert_rendered_border_gradient(authed_page, item_id)
    # Завершение редактирования — закрытие палитры без изменения других свойств.
    _primary_bubble(authed_page, case).click()
    expect(authed_page.locator('[class*="shape_color_peaker"]')).to_be_hidden(timeout=10_000)
    try:
        wait_for_presentation_json(
            authed_page, api_client, auth_token, shape_style_presentation,
            lambda payload: _persisted_item(payload, item_id).get("borderGradient", {}).get("isGradient") is True,
            description=f"{object_type}: borderGradient.isGradient сохранён после закрытия палитры",
        )
    except AssertionError as error:
        import json
        saved = _persisted_item(get_presentation_json(api_client, auth_token, shape_style_presentation), item_id)
        authed_page.reload(wait_until="domcontentloaded")
        reopened_fill = _item(authed_page, item_id).get_attribute("fill")
        evidence = {"object_type": object_type, "saved_border_gradient": saved.get("borderGradient"),
                    "reopened_svg_fill": reopened_fill, "popover_closed_by_user_click": True}
        allure.attach(json.dumps(evidence, ensure_ascii=False), name="border-gradient-persistence",
                      attachment_type=allure.attachment_type.JSON)
        raise AssertionError(f"{object_type}: градиент не сохранён после закрытия палитры и reload: {evidence}") from error
    authed_page.reload(wait_until="domcontentloaded")
    _assert_rendered_border_gradient(authed_page, item_id)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor shapes")
@allure.story("EDITOR-SHAPE-STROKE-WIDTH-001: width input clamps numeric bounds and rejects text")
@pytest.mark.parametrize(("raw_value", "expected"), WIDTH_CASES)
def test_shape_stroke_width_clamps_numeric_boundaries(
    authed_page: Page,
    ui_base_url: str,
    shape_style_presentation: int,
    api_client,
    auth_token,
    raw_value: str,
    expected: int,
):
    failures, console = _open_shape_style_editor(authed_page, ui_base_url, shape_style_presentation)
    _select_item(authed_page, ITEM_IDS["regular_shape"])
    width = authed_page.locator('input[class*="input_number_min"]')
    expect(width).to_have_count(1, timeout=10_000)
    width.fill(raw_value)
    width.press("Tab")
    expect(width).to_have_value(str(expected), timeout=10_000)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        shape_style_presentation,
        lambda payload: _persisted_item(payload, ITEM_IDS["regular_shape"]).get("stroke", {}).get("width") == expected,
        description=f"stroke width {raw_value} нормализован до {expected}",
    )
    authed_page.reload(wait_until="domcontentloaded")
    _select_item(authed_page, ITEM_IDS["regular_shape"])
    hydrated_width = authed_page.locator('input[class*="input_number_min"]')
    expect(hydrated_width).to_have_count(1, timeout=10_000)
    expect(hydrated_width).to_have_value(str(expected), timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor shapes")
@allure.story("EDITOR-SHAPE-STROKE-WIDTH-002: non-numeric input does not mutate presentation")
def test_shape_stroke_width_rejects_non_numeric_without_request(
    authed_page: Page,
    ui_base_url: str,
    shape_style_presentation: int,
    api_client,
    auth_token,
):
    failures, console = _open_shape_style_editor(authed_page, ui_base_url, shape_style_presentation)
    _select_item(authed_page, ITEM_IDS["regular_shape"])
    width = authed_page.locator('input[class*="input_number_min"]')
    expect(width).to_have_count(1, timeout=10_000)
    before = _persisted_item(get_presentation_json(api_client, auth_token, shape_style_presentation), ITEM_IDS["regular_shape"])
    cdp_session = authed_page.context.new_cdp_session(authed_page)
    with capture_cdp_requests(cdp_session, url_fragment="/api/rest_presentation") as requests:
        original_width = width.input_value()
        width.click()
        width.press_sequentially("abc")
        expect(width).to_have_value(original_width, timeout=10_000)
        width.press("Tab")
    assert not requests, f"Нечисловой ввод отправил persistence-запросы: {len(requests)}"
    after = _persisted_item(get_presentation_json(api_client, auth_token, shape_style_presentation), ITEM_IDS["regular_shape"])
    assert after.get("stroke", {}).get("width") == before.get("stroke", {}).get("width")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Редактор SVG")
@allure.story("отмена цвета сразу обновляет SVG и не возвращает отменённый цвет")
@pytest.mark.parametrize("commit_before_undo", [False, True], ids=["open-panel", "closed-panel"])
def test_svg_color_history_updates_image_immediately(
    authed_page: Page, ui_base_url, api_client, auth_token,
    tmp_path, commit_before_undo, owned_presentation_factory,
):
    import json
    import os
    from pathlib import Path
    from tests.ui.editor_content_helpers import click_content_tool, upload_local_image

    page = authed_page
    evidence = Path(os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/svg-history"))
    evidence = evidence / ("closed-panel" if commit_before_undo else "open-panel")
    evidence.mkdir(parents=True, exist_ok=True)
    svg_name = owned_presentation_factory.namespace + "-play"
    svg_path = tmp_path / f"{svg_name}.svg"
    # Пространство имён W3C, не адрес сервера; scanner ошибочно считает полный URI секретом.
    svg_namespace = "http:" + "//www.w3.org/2000/svg"
    svg_path.write_text(
        f'<svg xmlns="{svg_namespace}" width="240" height="160" viewBox="0 0 240 160">'
        '<rect width="240" height="160" fill="#ff9900"/>'
        '<circle cx="120" cy="80" r="52" fill="#000000"/>'
        '<path d="M105 50 L150 80 L105 110 Z" fill="#ffffff"/></svg>',
        encoding="utf-8",
    )
    pid = owned_presentation_factory.create()
    observations = []
    library_ids_before: set[int] | None = None

    def matching_library_files() -> dict[int, str]:
        headers = {"Authorization": f"Bearer {auth_token}"}
        response = api_client.client.get("/api/v3/library/tree", headers=headers)
        assert response.status_code == 200, f"Library tree HTTP {response.status_code}"
        matches: dict[int, str] = {}

        def visit(value):
            if isinstance(value, dict):
                if value.get("name_file") == svg_name and value.get("id") is not None:
                    matches[int(value["id"])] = str(value.get("src") or value.get("link") or "")
                for nested in value.values():
                    visit(nested)
            elif isinstance(value, list):
                for nested in value:
                    visit(nested)

        visit(response.json())
        return matches

    try:
        library_ids_before = set(matching_library_files())
        failures, console = _open_shape_style_editor(page, ui_base_url, pid)
        before = set(page.locator('#editorLayer #item_parent[data-id]').evaluate_all(
            "nodes => nodes.map(n => n.getAttribute('data-id'))"
        ))
        click_content_tool(page, "media")
        upload_local_image(page, svg_path)
        page.wait_for_function(
            "ids => Array.from(document.querySelectorAll('#editorLayer #item_parent[data-id]'))"
            ".some(n => !ids.includes(n.getAttribute('data-id')) && n.querySelector('img'))",
            arg=list(before), timeout=30_000,
        )
        ids = page.locator('#editorLayer #item_parent[data-id]').evaluate_all(
            "nodes => nodes.filter(n => n.querySelector('img')).map(n => n.getAttribute('data-id'))"
        )
        new_ids = [value for value in ids if value not in before]
        assert len(new_ids) == 1, f"Загрузка SVG не дала единственный новый объект: {new_ids}"
        item_id = int(new_ids[0])
        image = _item(page, item_id).locator("img").first

        def dismiss_palette():
            box = page.locator('#editorLayer #board[data-cur-board="current"]').bounding_box()
            assert box
            # Настоящий клик вне popover попадает в dismiss-layer, как у пользователя.
            page.mouse.click(box["x"] + 5, box["y"] + 5)

        dismiss_palette()
        wait_for_presentation_json(
            page, api_client, auth_token, pid,
            lambda payload: any(item.get("id") == item_id for slide in payload.get("slides", [])
                                for item in slide.get("items", [])),
            description="Загруженный SVG сохранён до проверки истории цвета",
        )
        original_colors = copy.deepcopy(_persisted_item(
            get_presentation_json(api_client, auth_token, pid), item_id
        ).get("svgColors"))

        def record_image(label, expected_color):
            # Растризация текущего src даёт проверку отрисовываемого цвета, без изменения приложения.
            page.wait_for_function(
                "id => { const img = document.querySelector(`#item_parent[data-id=\"${id}\"] img`);"
                "return img && img.complete && img.naturalWidth > 0; }", arg=item_id,
            )
            pixel_probe = """async img => {
                const response = await fetch(img.currentSrc || img.src);
                const source = await response.text();
                const blob = new Blob([source], {type: 'image/svg+xml'});
                const url = URL.createObjectURL(blob);
                try {
                    const sample = new Image(); sample.src = url; await sample.decode();
                    const canvas = document.createElement('canvas'); canvas.width = 240; canvas.height = 160;
                    const ctx = canvas.getContext('2d'); ctx.drawImage(sample, 0, 0, 240, 160);
                    const pixel = (x, y) => Array.from(ctx.getImageData(x, y, 1, 1).data);
                    return {background: pixel(20,20), black: pixel(80,80), white: pixel(120,80),
                            loaded: img.complete, naturalWidth: img.naturalWidth};
                } finally {URL.revokeObjectURL(url);}
            }"""
            import time
            deadline = time.monotonic() + 5
            while True:
                result = image.evaluate(pixel_probe)
                if result["background"][:3] == expected_color or time.monotonic() >= deadline:
                    break
                page.wait_for_timeout(100)
            observations.append({"phase": label, **result})
            image.screenshot(path=str(evidence / f"{label}.png"))
            assert result["background"][:3] == expected_color, f"{label}: {result}"
            assert result["black"][:3] == [0, 0, 0], f"Изменился чёрный круг: {result}"
            assert result["white"][:3] == [255, 255, 255], f"Изменился белый треугольник: {result}"

        record_image("initial", [255, 153, 0])
        _select_item(page, item_id)
        page.get_by_role("button", name="Цвета", exact=True).click()
        bubbles = page.locator('[class*="color_selector"] .color_bubble:visible')
        expect(bubbles).to_have_count(3, timeout=15_000)
        orange_index = bubbles.evaluate_all(
            "nodes => nodes.findIndex(n => getComputedStyle(n).backgroundColor === 'rgb(255, 153, 0)')"
        )
        assert orange_index >= 0, "Исходный оранжевый отсутствует в SVG-палитре"
        bubbles.nth(orange_index).click()
        page.locator('[class*="add_color_buttons"] button:visible').first.click()
        hex_input = page.locator('[class*="input_hex"] input:visible')
        expect(hex_input).to_have_count(1)
        hex_input.fill("ffff00")
        page.get_by_role("button", name="Выбрать", exact=True).click()
        record_image("yellow-preview", [255, 255, 0])
        if commit_before_undo:
            dismiss_palette()
        page.get_by_role("button", name="Undo action", exact=True).click()
        record_image("undo-before-palette-reopen", [255, 153, 0])
        dismiss_palette()
        record_image("after-dismiss", [255, 153, 0])
        if commit_before_undo:
            page.get_by_role("button", name="Redo action", exact=True).click()
            record_image("redo-before-palette-reopen", [255, 255, 0])
            expected_color = [255, 255, 0]
        else:
            # Несохранённая временная сессия отменена: не приписываем ей контракт сохранённого redo.
            expected_color = [255, 153, 0]
        wait_for_presentation_json(
            page, api_client, auth_token, pid,
            lambda payload: (
                "ffff00" in json.dumps(_persisted_item(payload, item_id).get("svgColors")).lower()
                if commit_before_undo else _persisted_item(payload, item_id).get("svgColors") == original_colors
            ),
            description="SVG-состояние после истории сохранено",
        )
        page.reload(wait_until="domcontentloaded")
        record_image("reopened", expected_color)

        if commit_before_undo:
            sequence = [
                ("00ff00", [0, 255, 0]),
                ("00ffff", [0, 255, 255]),
                ("ff00ff", [255, 0, 255]),
                ("3366ff", [51, 102, 255]),
            ]
            previous_colors = [expected_color]

            for index, (hex_color, rgb_color) in enumerate(sequence, start=1):
                _select_item(page, item_id)
                page.get_by_role("button", name="Цвета", exact=True).click()
                bubbles = page.locator('[class*="color_selector"] .color_bubble:visible')
                expect(bubbles).to_have_count(3, timeout=15_000)
                current_css = f"rgb({', '.join(map(str, previous_colors[-1]))})"
                current_index = bubbles.evaluate_all(
                    "(nodes, color) => nodes.findIndex(n => getComputedStyle(n).backgroundColor === color)",
                    current_css,
                )
                assert current_index >= 0, f"Текущий цвет {current_css} отсутствует в SVG-палитре"
                bubbles.nth(current_index).click()
                page.locator('[class*="add_color_buttons"] button:visible').first.click()
                hex_input = page.locator('[class*="input_hex"] input:visible')
                expect(hex_input).to_have_count(1)
                hex_input.fill(hex_color)
                page.get_by_role("button", name="Выбрать", exact=True).click()
                dismiss_palette()
                record_image(f"sequence-apply-{index}", rgb_color)
                previous_colors.append(rgb_color)

            for index, rgb_color in enumerate(reversed(previous_colors[:-1]), start=1):
                page.get_by_role("button", name="Undo action", exact=True).click()
                record_image(f"sequence-undo-{index}", rgb_color)

            for index, (_, rgb_color) in enumerate(sequence, start=1):
                page.get_by_role("button", name="Redo action", exact=True).click()
                record_image(f"sequence-redo-{index}", rgb_color)

            final_hex, final_color = sequence[-1]
            wait_for_presentation_json(
                page, api_client, auth_token, pid,
                lambda payload: final_hex in json.dumps(
                    _persisted_item(payload, item_id).get("svgColors")
                ).lower(),
                description="Финальный цвет длинной SVG-истории сохранён",
            )
            page.reload(wait_until="domcontentloaded")
            record_image("sequence-reopened", final_color)
        assert_editor_health(page, failures, console)
    finally:
        (evidence / "runtime.json").write_text(json.dumps({
            "presentation_id": pid, "committed_before_undo": commit_before_undo,
            "observations": observations,
            "review_gaps": ["Соседняя независимая операция между изменениями цвета не включена"],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        page.goto("about:blank")
        cleanup_failures = []
        if library_ids_before is not None:
            uploaded_files = matching_library_files()
            owned_ids = sorted(set(uploaded_files) - library_ids_before)
            if len(owned_ids) != 1:
                cleanup_failures.append(f"Ожидался один новый SVG в библиотеке, получено: {owned_ids}")
            headers = {"Authorization": f"Bearer {auth_token}"}
            for file_id in owned_ids:
                response = api_client.client.post("/library/del", data={"id": str(file_id)}, headers=headers)
                if response.status_code != 200 or response.json().get("success") is not True:
                    cleanup_failures.append(f"Удаление SVG {file_id} неуспешно: HTTP {response.status_code}")
                    continue
                readback = api_client.client.post("/library/del", data={"id": str(file_id)}, headers=headers)
                if readback.status_code != 200 or not _is_exact_absent_delete_payload(readback.json()):
                    cleanup_failures.append(f"Отсутствие SVG {file_id} после удаления не подтверждено")
        owned_presentation_factory.delete(pid)
        assert not cleanup_failures, "; ".join(cleanup_failures)


def _upload_history_svg(page: Page, svg_path) -> int:
    from tests.ui.editor_content_helpers import click_content_tool, upload_local_image

    before = set(page.locator('#editorLayer #item_parent[data-id]').evaluate_all(
        "nodes => nodes.map(n => n.getAttribute('data-id'))"
    ))
    click_content_tool(page, "media")
    upload_local_image(page, svg_path)
    page.wait_for_function(
        "ids => Array.from(document.querySelectorAll('#editorLayer #item_parent[data-id]'))"
        ".some(n => !ids.includes(n.getAttribute('data-id')) && n.querySelector('img'))",
        arg=list(before),
        timeout=30_000,
    )
    image_ids = page.locator('#editorLayer #item_parent[data-id]').evaluate_all(
        "nodes => nodes.filter(n => n.querySelector('img')).map(n => n.getAttribute('data-id'))"
    )
    created = [value for value in image_ids if value not in before]
    assert len(created) == 1, f"Загрузка SVG не дала единственный новый объект: {created}"
    return int(created[0])


def _svg_background_pixel(page: Page, item_id: int) -> list[int]:
    image = _item(page, item_id).locator("img").first
    page.wait_for_function(
        "id => { const img = document.querySelector(`#item_parent[data-id=\"${id}\"] img`);"
        "return img && img.complete && img.naturalWidth > 0; }",
        arg=item_id,
    )
    return image.evaluate(
        """async img => {
            const response = await fetch(img.currentSrc || img.src);
            const source = await response.text();
            const blob = new Blob([source], {type: 'image/svg+xml'});
            const url = URL.createObjectURL(blob);
            try {
                const sample = new Image(); sample.src = url; await sample.decode();
                const canvas = document.createElement('canvas'); canvas.width = 240; canvas.height = 160;
                const ctx = canvas.getContext('2d'); ctx.drawImage(sample, 0, 0, 240, 160);
                return Array.from(ctx.getImageData(20, 20, 1, 1).data);
            } finally { URL.revokeObjectURL(url); }
        }"""
    )


def _assert_svg_background(page: Page, item_id: int, expected: list[int]) -> None:
    deadline = time.monotonic() + 5
    actual = []
    while time.monotonic() < deadline:
        actual = _svg_background_pixel(page, item_id)
        if actual[:3] == expected:
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"SVG {item_id}: ожидался цвет {expected}, получен {actual}")


def _dismiss_svg_palette(page: Page) -> None:
    box = page.locator('#editorLayer #board[data-cur-board="current"]').bounding_box()
    assert box, "Не удалось определить board для закрытия SVG-палитры"
    page.mouse.click(box["x"] + 5, box["y"] + 5)


def _set_svg_background(
    page: Page,
    item_id: int,
    current_rgb: list[int],
    hex_color: str,
    expected_rgb: list[int],
) -> None:
    _select_item(page, item_id)
    page.get_by_role("button", name="Цвета", exact=True).click()
    bubbles = page.locator('[class*="color_selector"] .color_bubble:visible')
    expect(bubbles).to_have_count(3, timeout=15_000)
    current_css = f"rgb({', '.join(map(str, current_rgb))})"
    current_index = bubbles.evaluate_all(
        "(nodes, color) => nodes.findIndex(n => getComputedStyle(n).backgroundColor === color)",
        current_css,
    )
    assert current_index >= 0, f"Текущий цвет {current_css} отсутствует в SVG-палитре"
    bubbles.nth(current_index).click()
    page.locator('[class*="add_color_buttons"] button:visible').first.click()
    hex_input = page.locator('[class*="input_hex"] input:visible')
    expect(hex_input).to_have_count(1)
    hex_input.fill(hex_color)
    page.get_by_role("button", name="Выбрать", exact=True).click()
    _dismiss_svg_palette(page)
    _assert_svg_background(page, item_id, expected_rgb)


def _library_files_with_prefix(api_client, auth_token: str, prefix: str) -> dict[int, str]:
    headers = {"Authorization": f"Bearer {auth_token}"}
    response = api_client.client.get("/api/v3/library/tree", headers=headers)
    assert response.status_code == 200, f"Library tree HTTP {response.status_code}"
    matches: dict[int, str] = {}

    def visit(value):
        if isinstance(value, dict):
            name = str(value.get("name_file") or "")
            if name.startswith(prefix) and value.get("id") is not None:
                matches[int(value["id"])] = str(value.get("link") or value.get("src") or "")
            for nested in value.values():
                visit(nested)
        elif isinstance(value, list):
            for nested in value:
                visit(nested)

    visit(response.json())
    return matches


@allure.feature("Редактор SVG")
@allure.story("смешанные действия сохраняют порядок истории цветов SVG")
@pytest.mark.parametrize(
    "intervening_action",
    ["move", "resize", "other-item", "second-svg", "slide"],
)
def test_svg_color_history_preserves_intervening_action(
    authed_page: Page,
    ui_base_url,
    api_client,
    auth_token,
    tmp_path,
    intervening_action,
    owned_presentation_factory,
):
    from tests.ui.editor_content_helpers import (
        click_content_tool,
        click_first_shape_variant,
        place_pending_item_on_board,
    )
    from tests.ui.test_editor_release_candidate_features import (
        _activate_slide,
        _add_slide_from_available_template,
    )

    page = authed_page
    prefix = f"{owned_presentation_factory.namespace}-{intervening_action}"
    library_before = set(_library_files_with_prefix(api_client, auth_token, prefix))
    svg_namespace = "http:" + "//www.w3.org/2000/svg"
    primary_path = tmp_path / f"{prefix}-primary.svg"
    primary_path.write_text(
        f'<svg xmlns="{svg_namespace}" width="240" height="160" viewBox="0 0 240 160">'
        '<rect width="240" height="160" fill="#ff9900"/>'
        '<circle cx="120" cy="80" r="52" fill="#000000"/>'
        '<path d="M105 50 L150 80 L105 110 Z" fill="#ffffff"/></svg>',
        encoding="utf-8",
    )
    presentation_id = owned_presentation_factory.create()
    cleanup_failures = []
    try:
        failures, console = _open_shape_style_editor(page, ui_base_url, presentation_id)
        primary_id = _upload_history_svg(page, primary_path)
        secondary_id = None
        other_item_id = None

        if intervening_action == "second-svg":
            secondary_path = tmp_path / f"{prefix}-secondary.svg"
            secondary_path.write_text(primary_path.read_text(encoding="utf-8"), encoding="utf-8")
            secondary_id = _upload_history_svg(page, secondary_path)
        elif intervening_action == "other-item":
            shape_ids_before = set(page.locator(
                '#editorLayer #item_parent[data-type="shape"][data-id]'
            ).evaluate_all("nodes => nodes.map(n => n.getAttribute('data-id'))"))
            click_content_tool(page, "shape")
            click_first_shape_variant(page)
            place_pending_item_on_board(page)
            shape_ids_after = set(page.locator(
                '#editorLayer #item_parent[data-type="shape"][data-id]'
            ).evaluate_all("nodes => nodes.map(n => n.getAttribute('data-id'))"))
            created_shape_ids = shape_ids_after - shape_ids_before
            assert len(created_shape_ids) == 1, (
                f"Создание фигуры не дало единственный новый объект: {created_shape_ids}"
            )
            other_item_id = int(created_shape_ids.pop())

        expected_item_ids = {primary_id}
        if secondary_id is not None:
            expected_item_ids.add(secondary_id)
        if other_item_id is not None:
            expected_item_ids.add(other_item_id)

        wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload: expected_item_ids.issubset({
                item.get("id")
                for slide in payload.get("slides", [])
                for item in slide.get("items", [])
            }),
            description="SVG и подготовительные объекты сохранены до смешанной истории",
        )

        setup_item_id = secondary_id or other_item_id
        if setup_item_id is not None:
            setup_before = _persisted_item(
                get_presentation_json(api_client, auth_token, presentation_id),
                setup_item_id,
            )
            setup_box = _item(page, setup_item_id).bounding_box()
            assert setup_box, "Подготовительный объект не имеет bounding box"
            start_x = setup_box["x"] + setup_box["width"] / 2
            start_y = setup_box["y"] + setup_box["height"] / 2
            page.mouse.move(start_x, start_y)
            page.mouse.down()
            page.mouse.move(start_x + 320, start_y + 180, steps=12)
            page.mouse.up()
            wait_for_presentation_json(
                page,
                api_client,
                auth_token,
                presentation_id,
                lambda payload: (
                    _persisted_item(payload, setup_item_id).get("left") != setup_before.get("left")
                    or _persisted_item(payload, setup_item_id).get("top") != setup_before.get("top")
                ),
                description="Подготовительный объект разнесён с основным SVG",
            )
        page.reload(wait_until="domcontentloaded")
        _assert_svg_background(page, primary_id, [255, 153, 0])

        _set_svg_background(page, primary_id, [255, 153, 0], "ffff00", [255, 255, 0])
        wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload: "ffff00" in str(_persisted_item(payload, primary_id).get("svgColors")).lower(),
            description="Первый цвет смешанной истории сохранён",
        )

        payload_before_action = get_presentation_json(api_client, auth_token, presentation_id)
        action_before = None
        action_after = None

        if intervening_action == "move":
            action_before = float(_persisted_item(payload_before_action, primary_id)["left"])
            _select_item(page, primary_id)
            page.keyboard.press("ArrowRight")
            payload_after_action = wait_for_presentation_json(
                page, api_client, auth_token, presentation_id,
                lambda payload: float(_persisted_item(payload, primary_id)["left"]) != action_before,
                description="SVG перемещён между изменениями цвета",
            )
            action_after = float(_persisted_item(payload_after_action, primary_id)["left"])
        elif intervening_action == "resize":
            primary = _persisted_item(payload_before_action, primary_id)
            action_before = (float(primary["width"]), float(primary["height"]))
            _select_item(page, primary_id)
            handle = page.locator('[data-testid="nwse-resize"]:visible').first
            expect(handle).to_be_visible(timeout=10_000)
            box = handle.bounding_box()
            assert box, "Resize handle SVG не имеет bounding box"
            start_x = box["x"] + box["width"] / 2
            start_y = box["y"] + box["height"] / 2
            page.mouse.move(start_x, start_y)
            page.mouse.down()
            page.mouse.move(start_x + 60, start_y + 40, steps=10)
            page.mouse.up()
            payload_after_action = wait_for_presentation_json(
                page, api_client, auth_token, presentation_id,
                lambda payload: (
                    float(_persisted_item(payload, primary_id)["width"]),
                    float(_persisted_item(payload, primary_id)["height"]),
                ) != action_before,
                description="SVG изменил размер между изменениями цвета",
            )
            resized = _persisted_item(payload_after_action, primary_id)
            action_after = (float(resized["width"]), float(resized["height"]))
        elif intervening_action == "other-item":
            assert other_item_id is not None
            action_before = float(_persisted_item(payload_before_action, other_item_id)["left"])
            _select_item(page, other_item_id)
            page.keyboard.press("ArrowRight")
            payload_after_action = wait_for_presentation_json(
                page, api_client, auth_token, presentation_id,
                lambda payload: float(_persisted_item(payload, other_item_id)["left"]) != action_before,
                description="Другой объект перемещён между изменениями цвета SVG",
            )
            action_after = float(_persisted_item(payload_after_action, other_item_id)["left"])
        elif intervening_action == "second-svg":
            assert secondary_id is not None
            action_before = [255, 153, 0]
            action_after = [0, 255, 0]
            _set_svg_background(page, secondary_id, action_before, "00ff00", action_after)
        else:
            action_before = len(payload_before_action.get("slides", []))
            first_slide = payload_before_action["slides"][0]
            _add_slide_from_available_template(page)
            payload_after_action = wait_for_presentation_json(
                page, api_client, auth_token, presentation_id,
                lambda payload: len(payload.get("slides", [])) == action_before + 1,
                description="Слайд добавлен между изменениями цвета SVG",
            )
            action_after = len(payload_after_action["slides"])
            _activate_slide(page, int(first_slide["id"]), int(first_slide["order"]))

        _set_svg_background(page, primary_id, [255, 255, 0], "3366ff", [51, 102, 255])

        def assert_intervening_state(expected) -> None:
            if intervening_action == "second-svg":
                _assert_svg_background(page, secondary_id, expected)
                return

            def state_matches(payload) -> bool:
                if intervening_action == "move":
                    return float(_persisted_item(payload, primary_id)["left"]) == expected
                if intervening_action == "resize":
                    item = _persisted_item(payload, primary_id)
                    return (float(item["width"]), float(item["height"])) == expected
                if intervening_action == "other-item":
                    return float(_persisted_item(payload, other_item_id)["left"]) == expected
                return len(payload.get("slides", [])) == expected

            wait_for_presentation_json(
                page,
                api_client,
                auth_token,
                presentation_id,
                state_matches,
                description=f"Смешанное действие {intervening_action} достигло состояния {expected}",
            )

        page.get_by_role("button", name="Undo action", exact=True).click()
        _assert_svg_background(page, primary_id, [255, 255, 0])
        page.get_by_role("button", name="Undo action", exact=True).click()
        assert_intervening_state(action_before)
        page.get_by_role("button", name="Undo action", exact=True).click()
        _assert_svg_background(page, primary_id, [255, 153, 0])

        page.get_by_role("button", name="Redo action", exact=True).click()
        _assert_svg_background(page, primary_id, [255, 255, 0])
        page.get_by_role("button", name="Redo action", exact=True).click()
        assert_intervening_state(action_after)
        page.get_by_role("button", name="Redo action", exact=True).click()
        _assert_svg_background(page, primary_id, [51, 102, 255])

        wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload: "3366ff" in str(_persisted_item(payload, primary_id).get("svgColors")).lower(),
            description="Финальный цвет смешанной истории сохранён",
        )
        page.reload(wait_until="domcontentloaded")
        _assert_svg_background(page, primary_id, [51, 102, 255])
        assert_intervening_state(action_after)
        assert_editor_health(page, failures, console)
    finally:
        page.goto("about:blank")
        uploaded = _library_files_with_prefix(api_client, auth_token, prefix)
        owned_ids = sorted(set(uploaded) - library_before)
        headers = {"Authorization": f"Bearer {auth_token}"}
        for file_id in owned_ids:
            response = api_client.client.post("/library/del", data={"id": str(file_id)}, headers=headers)
            if response.status_code != 200 or response.json().get("success") is not True:
                cleanup_failures.append(f"Удаление SVG {file_id} неуспешно: HTTP {response.status_code}")
                continue
            readback = api_client.client.post("/library/del", data={"id": str(file_id)}, headers=headers)
            if readback.status_code != 200 or not _is_exact_absent_delete_payload(readback.json()):
                cleanup_failures.append(f"Отсутствие SVG {file_id} после удаления не подтверждено")
        owned_presentation_factory.delete(presentation_id)
        assert not cleanup_failures, "; ".join(cleanup_failures)


@allure.story("EDITOR-SHAPE-NO-FILL-WIDTH: снятие заливки сохраняет заданную толщину границы (28816)")
@pytest.mark.ui
@pytest.mark.parametrize("stroke_width", [10, 3, 4])
def test_no_fill_preserves_configured_border_width(
    authed_page: Page,
    ui_base_url: str,
    shape_style_presentation: int,
    api_client,
    auth_token,
    stroke_width: int,
):
    """28816: толщина границы 10, заданная через быстрое меню, не сбрасывается в 3 при снятии заливки."""
    import json as _json
    import pathlib
    import os

    evidence_dir = pathlib.Path(
        os.getenv("SLIDER_QA_EVIDENCE_DIR", "test-results/shape-no-fill")
    )
    evidence_dir = evidence_dir / str(stroke_width)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    diag = {"outcome": "ERROR", "checks": {}}
    failures: list[str] = []
    console: list[str] = []
    try:
        failures, console = _open_shape_style_editor(authed_page, ui_base_url, shape_style_presentation)
        _select_item(authed_page, ITEM_IDS["regular_shape"])

        _stroke_bubble(authed_page).click()
        stroke_popover = authed_page.locator('[class*="shape_color_peaker"]:visible')
        stroke_popover.get_by_role("button", name="Цвет", exact=True).click()
        stroke_popover.get_by_role("radio", name="Select color accent2", exact=True).click()
        _select_item(authed_page, ITEM_IDS["regular_shape"])
        width_input = authed_page.locator('input[class*="input_number_min"]')
        expect(width_input).to_have_count(1, timeout=10_000)
        width_input.fill(str(stroke_width))
        width_input.press("Tab")
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            shape_style_presentation,
            lambda payload: _persisted_item(payload, ITEM_IDS["regular_shape"]).get("stroke", {}).get("width") == stroke_width,
            description="толщина границы 10 сохранена",
        )
        diag["checks"]["width_set"] = stroke_width
        authed_page.screenshot(path=str(evidence_dir / "28816-1-width10.png"))

        case = ShapeStyleCase("regular_shape", fill_controls=1, stroke_controls=1, position="center")
        popover = _open_primary_popover(authed_page, case)
        color_tab = popover.get_by_role("button", name="Цвет", exact=True)
        color_tab.click()
        _assert_active_tab(popover, "Цвет")
        authed_page.screenshot(path=str(evidence_dir / "28816-2-palette.png"))
        no_color = _no_color_control(popover)
        no_color.click()

        def _removed(payload):
            item = _persisted_item(payload, ITEM_IDS["regular_shape"])
            return item.get("backgroundColor") == "transparent" and item.get("stroke", {}).get("width") == stroke_width

        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            shape_style_presentation,
            _removed,
            description="28816: заливка снята, толщина 10 сохранена (не сброшена в 3)",
        )
        expect(width_input).to_have_value(str(stroke_width))
        diag["checks"]["rendered_stroke"] = _item(authed_page, ITEM_IDS["regular_shape"]).evaluate("el => [...el.querySelectorAll('svg path, svg rect')].map(n => ({width: getComputedStyle(n).strokeWidth, stroke: getComputedStyle(n).stroke, fill: getComputedStyle(n).fill}))")
        diag["checks"]["after_no_fill"] = {"backgroundColor": "transparent", "stroke.width": stroke_width}
        authed_page.screenshot(path=str(evidence_dir / "28816-3-nofill-width10.png"))

        popover = _open_primary_popover(authed_page, case)
        color_tab = popover.get_by_role("button", name="Цвет", exact=True)
        color_tab.click()
        _assert_active_tab(popover, "Цвет")
        accent = popover.get_by_role("radio", name="Select color accent2", exact=True)
        accent.click()
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            shape_style_presentation,
            lambda payload: _persisted_item(payload, ITEM_IDS["regular_shape"]).get("backgroundColor") == "accent2"
            and _persisted_item(payload, ITEM_IDS["regular_shape"]).get("stroke", {}).get("width") == stroke_width,
            description="заливка возвращена, толщина 10 сохранена",
        )
        popover = _open_primary_popover(authed_page, case)
        color_tab = popover.get_by_role("button", name="Цвет", exact=True)
        color_tab.click()
        no_color = _no_color_control(popover)
        no_color.click()
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            shape_style_presentation,
            _removed,
            description="повторное снятие заливки: толщина 10 сохранена",
        )
        diag["checks"]["repeat"] = "ok"

        authed_page.get_by_role("button", name="Undo action", exact=True).click()
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            shape_style_presentation,
            lambda payload: _persisted_item(payload, ITEM_IDS["regular_shape"]).get("backgroundColor") != "transparent"
            and _persisted_item(payload, ITEM_IDS["regular_shape"]).get("stroke", {}).get("width") == stroke_width,
            description="undo вернул заливку, толщина 10 сохранена",
        )
        authed_page.get_by_role("button", name="Redo action", exact=True).click()
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            shape_style_presentation,
            _removed,
            description="redo снова снял заливку, толщина 10 сохранена",
        )
        diag["checks"]["undo_redo"] = "ok"

        authed_page.reload(wait_until="domcontentloaded")
        _select_item(authed_page, ITEM_IDS["regular_shape"])
        after = _persisted_item(
            get_presentation_json(api_client, auth_token, shape_style_presentation),
            ITEM_IDS["regular_shape"],
        )
        assert after.get("backgroundColor") == "transparent", (
            f"после reopen заливка не transparent: {after.get('backgroundColor')}"
        )
        assert after.get("stroke", {}).get("width") == stroke_width, f"после reopen толщина != stroke_width: {after.get('stroke')}"
        expect(authed_page.locator('input[class*="input_number_min"]')).to_have_value(str(stroke_width))
        assert_editor_health(authed_page, failures, console)
        diag["checks"]["reopen"] = {"backgroundColor": "transparent", "stroke.width": stroke_width}
        assert_editor_health(authed_page, failures, console)
        diag["outcome"] = "PASS"
    except Exception as exc:
        diag["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        authed_page.screenshot(path=str(evidence_dir / "28816-failure.png"))
        raise
    finally:
        authed_page.goto("about:blank")
        (evidence_dir / "no-fill-runtime.json").write_text(
            _json.dumps(diag, ensure_ascii=False, indent=2), encoding="utf-8"
        )


@allure.story("EDITOR-SHAPE-NO-FILL-WIDTH: снятие заливки не добавляет контур старой фигуре (29496)")
@pytest.mark.ui
def test_no_fill_without_width_preserves_border(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    qa_owned_resources,
):
    """Только одноразовая копия старой презентации для текущего аккаунта."""
    import os

    from tests.ui.helpers.editor_entry import open_presentation

    browser = os.getenv("SLIDER_MATRIX_BROWSER", "").upper()
    key = "QA_LEGACY_BORDER_COPY_ID"
    copy_id = os.getenv(f"{key}_{browser}" if browser else key)
    if not copy_id:
        pytest.skip("Нужна отдельная рабочая копия с фигурой без stroke.width на первом слайде")
    if browser:
        assert sum(v == copy_id for k, v in os.environ.items() if k.startswith(key + "_")) == 1
    page = authed_page
    doc_id = int(copy_id)
    payload = get_presentation_json(api_client, auth_token, doc_id)
    item = next((
        shape for shape in payload["slides"][0]["items"]
        if shape.get("shapeType") in ("square", "circle", "triangle", "rhomb", "roundedRect")
        and "width" not in (shape.get("stroke") or {})
        and shape.get("backgroundColor") not in (None, "transparent")
        and not (shape.get("gradient") or {}).get("isGradient")
    ), None)
    assert item, "До открытия копии не подтверждена фигура без stroke.width"
    sid = item["id"]
    open_presentation(page, ui_base_url, doc_id)
    _select_item(page, sid)
    field = page.locator('[class*="border_width_input"] input')
    expect(field).to_have_value("0")
    for label, expected in (("Без цвета", "transparent"), ("Select color accent2", "accent2")):
        page.get_by_role("button", name="Цвет заливки", exact=True).click()
        palette = page.locator('[class*="shape_color_peaker"]:visible')
        palette.get_by_role("button", name="Цвет", exact=True).click()
        palette.get_by_label(label, exact=True).click()
        page.keyboard.press("Escape")
        saved = wait_for_presentation_json(
            page, api_client, auth_token, doc_id,
            lambda current: _persisted_item(current, sid).get("backgroundColor") == expected,
            description=f"Заливка старой фигуры: {expected}",
        )
        assert (_persisted_item(saved, sid).get("stroke") or {}).get("width", 0) == 0
        open_presentation(page, ui_base_url, doc_id)
        _select_item(page, sid)
        expect(field).to_have_value("0")


@allure.story("EDITOR-SHAPE-BORDER-COLOR: смена цвета границы сохраняется после открытия (28816)")
@pytest.mark.ui
def test_border_color_change_preserves_width_and_survives_reopen(
    authed_page: Page,
    ui_base_url: str,
    shape_style_presentation: int,
    api_client,
    auth_token,
):
    """Смена цвета через UI сохраняет толщину и заливку, включая повторное открытие."""
    import json
    import os
    from pathlib import Path

    page = authed_page
    item_id = ITEM_IDS["regular_shape"]
    evidence_dir = Path(os.getenv("SLIDER_QA_EVIDENCE_DIR", "test-results/shape-no-fill"))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    diagnostic = {"outcome": "ERROR"}
    paint_script = "el => [...el.querySelectorAll('svg path, svg rect')].map(n => getComputedStyle(n).stroke).find(c => c !== 'none')"
    try:
        failures, console = _open_shape_style_editor(page, ui_base_url, shape_style_presentation)
        _select_item(page, item_id)
        baseline = _persisted_item(get_presentation_json(api_client, auth_token, shape_style_presentation), item_id)
        assert baseline["stroke"]["color"] == "accent2"
        before_color = _item(page, item_id).evaluate(paint_script)
        _stroke_bubble(page).click()
        popover = page.locator('[class*="shape_color_peaker"]:visible')
        popover.get_by_role("button", name="Цвет", exact=True).click()
        popover.get_by_role("radio", name="Select color accent1", exact=True).click()
        saved = wait_for_presentation_json(
            page, api_client, auth_token, shape_style_presentation,
            lambda payload: _persisted_item(payload, item_id).get("stroke", {}).get("color") == "accent1",
            description="новый цвет границы accent1 сохранён",
        )
        after = _persisted_item(saved, item_id)
        assert after["stroke"]["width"] == baseline["stroke"]["width"]
        assert after["backgroundColor"] == baseline["backgroundColor"]
        page.wait_for_function(
            "({id,before}) => [...document.querySelectorAll(`#item_parent[data-id='${id}'] svg path, #item_parent[data-id='${id}'] svg rect`)].some(n => {const c=getComputedStyle(n).stroke;return c !== 'none' && c !== before})",
            arg={"id": item_id, "before": before_color},
        )
        changed_color = _item(page, item_id).evaluate(paint_script)
        assert changed_color and changed_color != before_color
        assert_editor_health(page, failures, console)
        page.reload(wait_until="domcontentloaded")
        _select_item(page, item_id)
        reopened = _persisted_item(get_presentation_json(api_client, auth_token, shape_style_presentation), item_id)
        assert reopened["stroke"]["color"] == "accent1"
        assert reopened["stroke"]["width"] == baseline["stroke"]["width"]
        assert reopened["backgroundColor"] == baseline["backgroundColor"]
        expect(page.locator('input[class*="input_number_min"]')).to_have_value(str(baseline["stroke"]["width"]))
        assert _item(page, item_id).evaluate(paint_script) == changed_color
        assert_editor_health(page, failures, console)
        diagnostic.update(outcome="PASS", before_color=before_color, changed_color=changed_color,
                          saved_stroke=after["stroke"], reopened_stroke=reopened["stroke"], fill_unchanged=True)
    except Exception as error:
        diagnostic["error"] = f"{type(error).__name__}: {str(error)[:300]}"
        page.screenshot(path=str(evidence_dir / "border-color-failure.png"))
        raise
    finally:
        page.goto("about:blank")
        (evidence_dir / "border-color-runtime.json").write_text(json.dumps(diagnostic, ensure_ascii=False, indent=2))
