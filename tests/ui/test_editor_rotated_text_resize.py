"""Задача 29000. Геометрия текста и рамки во время изменения ширины."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.helpers.presentation_fixtures import (
    _format_painter_presentation_json,
    _shape_item,
    _text_item,
)
from tests.ui.test_editor_layout_user_flow import layout_document

pytestmark = [pytest.mark.ui, pytest.mark.stage_delta, pytest.mark.concurrent_safe("owned")]

ITEM_ID = 1001
EDITOR_ITEM = f'#editorLayer #item_parent[data-id="{ITEM_ID}"][data-inboard="1"]'
TOLERANCE = 1.0

MEASURE = r"""({selector, side}) => {
    const node = document.querySelector(selector);
    if (!node) throw new Error("Редактируемый объект отсутствует");
    const style = getComputedStyle(node);
    const matrix = new DOMMatrixReadOnly(style.transform);
    const rect = node.getBoundingClientRect();
    const board = node.closest('[data-cur-board="current"]').getBoundingClientRect();
    const width = parseFloat(style.width);
    const height = parseFloat(style.height);
    // Восстанавливаем локальный угол из экранных габаритов, не принимая AABB за угол.
    const project = (x, y) => [matrix.a * x + matrix.c * y, matrix.b * x + matrix.d * y];
    const corners = [project(0, 0), project(width, 0), project(0, height), project(width, height)];
    const xs = corners.map(point => point[0]);
    const ys = corners.map(point => point[1]);
    const scale = Math.max(rect.width, rect.height) /
        Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
    const corner = corners[side === "left" ? 1 : 0];
    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    let firstGlyph = null;
    for (let text = walker.nextNode(); text; text = walker.nextNode()) {
        const index = text.textContent.search(/\S/);
        if (index < 0) continue;
        const range = new Range();
        range.setStart(text, index);
        range.setEnd(text, index + 1);
        const glyph = range.getBoundingClientRect();
        if (glyph.width && glyph.height) {
            firstGlyph = [glyph.x, glyph.y];
            break;
        }
    }
    const marker = document.querySelector('[class*="resize_' + side + '"]');
    const frame = marker?.closest('.selection')?.getBoundingClientRect();
    return {
        at: performance.now(), width, height, glyph: firstGlyph,
        angle: Math.atan2(matrix.b, matrix.a) * 180 / Math.PI,
        anchor: [rect.x + (corner[0] - Math.min(...xs)) * scale,
                 rect.y + (corner[1] - Math.min(...ys)) * scale],
        board: [board.x, board.y, board.width, board.height],
        frame: frame ? [frame.x, frame.y, frame.width, frame.height] : null,
        scale
    };
}"""


def read_geometry(page, side, selector=EDITOR_ITEM):
    return page.evaluate(MEASURE, {"selector": selector, "side": side})


@pytest.fixture
def rotated_deck(
    api_client, auth_token, owned_presentation_factory, authed_page, ui_base_url, request,
):
    angle, object_type = request.param
    presentation_id = owned_presentation_factory.create()
    build_item = _shape_item if object_type == "shape" else _text_item
    item = build_item(
        id=ITEM_ID, angle=angle, transform=f"rotate({angle}deg)", value="QA editor",
        left=640, top=420, width=418.25, height=90, zIndex=1,
    )
    payload = _format_painter_presentation_json()
    items = [item]
    if object_type == "grouped":
        group_id = ITEM_ID + 10
        item.update(left=60, top=100, parentId=group_id, groupId=group_id)
        sibling = _shape_item(
            id=ITEM_ID + 1, left=480, top=20, width=120, height=80, zIndex=2,
            parentId=group_id, groupId=group_id, value="",
        )
        group = _shape_item(
            id=group_id, type="msoGroup", shapeType="msoGroup",
            value="", left=600, top=350, width=640, height=260, zIndex=1,
            isHidden=False, isLock=False, shape_container=[item, sibling],
        )
        items = [group]
    payload["slides"][0].update(items=items, itemCount=len(items), maxLayer=1)
    payload["maxId"] = max(entry["id"] for entry in items)
    payload["title"] = f"{owned_presentation_factory.namespace}-1"
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    open_editor(authed_page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")
    expect(authed_page.locator(EDITOR_ITEM)).to_be_visible(timeout=15_000)
    wait_until_board_scaled(authed_page)
    return presentation_id


def wait_until_board_scaled(authed_page, selector=EDITOR_ITEM):
    authed_page.evaluate("() => document.fonts.ready")
    authed_page.wait_for_function("""selector => {
        const node = document.querySelector(selector);
        if (!node) return false;
        const board = node.closest('[data-cur-board="current"]');
        if (!board) return false;
        const viewportWidth = board.getBoundingClientRect().width;
        return viewportWidth > 0 && viewportWidth < 1910;
    }""", arg=selector)


def visible_handle(page, side):
    handle = page.locator(f'[class*="resize_{side}"]:visible').first
    expect(handle).to_be_visible()
    return handle


def drag_width(page, angle, side, distance, steps=12, selector=EDITOR_ITEM):
    handle = visible_handle(page, side)
    handle.hover()
    box = handle.bounding_box()
    assert box is not None
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 2
    radians = math.radians(angle)
    direction = -1 if side == "left" else 1
    dx = math.cos(radians) * direction * distance
    dy = math.sin(radians) * direction * distance
    page.mouse.move(x, y)
    assert handle.evaluate("""node => {
        const r = node.getBoundingClientRect();
        const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
        return node === hit || node.contains(hit);
    }"""), "Курсор не попал в ручку ресайза"
    page.mouse.down()
    try:
        frames = []
        for index in range(1, steps + 1):
            page.mouse.move(x + dx * index / steps, y + dy * index / steps)
            # Два кадра дают отрисоваться обработчику resize и React.
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            frames.append(read_geometry(page, side, selector))
        return frames
    finally:
        page.mouse.up()
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")


def assert_anchored(before, frames):
    def board_relative(sample):
        return [p - start for p, start in zip(sample["anchor"], sample["board"][:2], strict=True)]

    target = board_relative(before)
    drift = max(math.dist(target, board_relative(sample)) for sample in frames)
    assert drift <= TOLERANCE, f"Смещение опорного угла относительно слайда {drift:.3f} px"


@pytest.mark.parametrize(
    "rotated_deck,side",
    [((angle, "text"), side) for angle in (0, 90, 180, 270, 37, 322) for side in ("left", "right")],
    ids=[f"{angle}-{side}" for angle in (0, 90, 180, 270, 37, 322) for side in ("left", "right")],
    indirect=["rotated_deck"],
)
def test_rotated_text_resize_stays_anchored(
    authed_page, rotated_deck, side, qa_artifact_dir,
):
    page = authed_page
    initial = read_geometry(page, side)
    assert initial["glyph"] is not None
    page.locator(EDITOR_ITEM).click()
    selected = read_geometry(page, side)
    frames = drag_width(page, selected["angle"], side, 64)
    finished = read_geometry(page, side)
    evidence = {"presentation": rotated_deck, "before": initial, "selected": selected,
                "frames": frames, "finished": finished}
    (qa_artifact_dir / "geometry.json").write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    assert selected["glyph"] is not None
    assert math.dist(initial["glyph"], selected["glyph"]) <= TOLERANCE
    assert finished["width"] > selected["width"] + 10
    assert_anchored(selected, [*frames, finished])
    assert all(frame["glyph"] is not None for frame in frames)
    if side == "right":
        assert max(math.dist(selected["glyph"], frame["glyph"]) for frame in frames) <= TOLERANCE
    else:
        angle = math.radians(selected["angle"])
        axis = (math.cos(angle), math.sin(angle))
        glyphs = [selected["glyph"], *(frame["glyph"] for frame in frames)]
        advances = [sum((point[i] - glyphs[0][i]) * axis[i] for i in (0, 1))
                    for point in glyphs]
        assert all(new <= old + TOLERANCE for old, new in zip(advances, advances[1:])), advances
    widths = [selected["width"], *(frame["width"] for frame in frames), finished["width"]]
    assert all(new >= old - TOLERANCE for old, new in zip(widths, widths[1:])), widths


@pytest.mark.parametrize("rotated_deck", [(322, "text")], indirect=True)
def test_repeated_rotated_resize_persists(
    authed_page, rotated_deck, api_client, auth_token, ui_base_url, qa_artifact_dir,
):
    page = authed_page
    page.locator(EDITOR_ITEM).click()
    before = read_geometry(page, "right")
    frames = []
    for index in range(12):
        frames.extend(drag_width(page, 322, "right", 45 if index % 2 == 0 else -35, steps=2))
    after = read_geometry(page, "right")
    (qa_artifact_dir / "series.json").write_text(
        json.dumps({"before": before, "frames": frames, "after": after}), encoding="utf-8",
    )
    assert after["width"] > before["width"] + 10
    assert_anchored(before, [*frames, after])

    def item_matches(payload):
        item = next(entry for entry in payload["slides"][0]["items"] if entry["id"] == ITEM_ID)
        return item["angle"] == 322 and abs(float(item["width"]) - after["width"]) <= 1

    wait_for_presentation_json(
        page, api_client, auth_token, rotated_deck, item_matches,
        description="ширина и угол после серии перетаскиваний",
    )
    open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={rotated_deck}")
    restored = read_geometry(page, "right")
    assert abs(restored["width"] - after["width"]) <= TOLERANCE
    assert_anchored(after, [restored])


@pytest.mark.parametrize("rotated_deck", [(37, "shape")], indirect=True)
def test_rotated_shape_still_resizes(authed_page, rotated_deck):
    page = authed_page
    page.locator(EDITOR_ITEM).click()
    before = read_geometry(page, "right")
    drag_width(page, 37, "right", 70)
    after = read_geometry(page, "right")
    assert after["width"] > before["width"] + 10


def wait_for_text_height(page, threshold, *, growth):
    page.wait_for_function("""({selector, threshold, growth}) => {
        const height = parseFloat(getComputedStyle(document.querySelector(selector)).height);
        return growth ? height > threshold : height < threshold;
    }""", arg={"selector": EDITOR_ITEM, "threshold": threshold, "growth": growth}, timeout=4000)


@pytest.mark.parametrize("rotated_deck", [(90, "text"), (37, "text")], indirect=True)
def test_rotated_text_auto_resize_keeps_anchor(authed_page, rotated_deck, qa_artifact_dir):
    page = authed_page
    host = page.locator(f'{EDITOR_ITEM} [data-text-type][data-text-id="{ITEM_ID}"]')
    textbox = host.locator('[contenteditable="true"]')
    expect(host).to_be_visible()
    box = host.bounding_box()
    assert box is not None
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    expect(textbox).to_be_focused()
    before = read_geometry(page, "right")

    textbox.press("End")
    textbox.press("Enter")
    page.keyboard.insert_text("Длинноесловодляпроверкипереносаиавторазмера")
    textbox.press("Enter")
    page.keyboard.insert_text("Ещё одна строка")
    expect(textbox).to_contain_text("Ещё одна строка")
    wait_for_text_height(page, before["height"] + 10, growth=True)
    grown = read_geometry(page, "right")
    assert grown["height"] > before["height"] + 10
    assert_anchored(before, [grown])

    textbox.press("ControlOrMeta+a")
    page.keyboard.insert_text("QA editor")
    expect(textbox).to_have_text("QA editor")
    wait_for_text_height(page, grown["height"] - 10, growth=False)
    shrunk = read_geometry(page, "right")
    (qa_artifact_dir / "auto-geometry.json").write_text(
        json.dumps({"before": before, "grown": grown, "shrunk": shrunk}), encoding="utf-8",
    )
    assert shrunk["height"] < grown["height"] - 10
    assert_anchored(before, [shrunk])


@pytest.mark.parametrize("rotated_deck", [(322, "text")], indirect=True)
def test_rotated_resize_undo_redo(authed_page, rotated_deck):
    page = authed_page
    page.locator(EDITOR_ITEM).click()
    states = [read_geometry(page, "right")]
    for distance in (56, -24, 40):
        drag_width(page, 322, "right", distance)
        snapshot = read_geometry(page, "right")
        change = snapshot["width"] - states[-1]["width"]
        assert change * math.copysign(1, distance) > 10
        assert_anchored(states[0], [snapshot])
        states.append(snapshot)

    for name, expected_states in (
        ("Undo action", reversed(states[:-1])),
        ("Redo action", states[1:]),
    ):
        control = page.get_by_role("button", name=name, exact=True)
        for expected in expected_states:
            control.click()
            restored = read_geometry(page, "right")
            assert abs(restored["width"] - expected["width"]) <= TOLERANCE
            assert abs(restored["angle"] - expected["angle"]) <= 0.1
            assert_anchored(expected, [restored])


@pytest.mark.parametrize("rotated_deck", [(322, "text")], indirect=True)
def test_fast_rotated_drag_commits_last_move(authed_page, rotated_deck, qa_artifact_dir):
    page = authed_page
    page.locator(EDITOR_ITEM).click()
    before = read_geometry(page, "right")
    handle = visible_handle(page, "right").bounding_box()
    assert handle is not None
    x = handle["x"] + handle["width"] / 2
    y = handle["y"] + handle["height"] / 2
    angle = math.radians(322)
    page.mouse.move(x, y)
    # Устанавливаем начало замера после позиционирования курсора.
    page.evaluate("""selector => {
        const width = document.querySelector(selector).getBoundingClientRect().width;
        window.qaResizeTiming = new Promise(resolve => {
            window.addEventListener("mousemove", () => {
                const start = performance.now();
                const watch = () => {
                    const current = document.querySelector(selector).getBoundingClientRect().width;
                    if (Math.abs(current - width) > 1) resolve(performance.now() - start);
                    else if (performance.now() - start > 1000) resolve(null);
                    else requestAnimationFrame(watch);
                };
                requestAnimationFrame(watch);
            }, {once: true});
        });
    }""", EDITOR_ITEM)
    page.mouse.down()
    try:
        page.mouse.move(x + 75 * math.cos(angle), y + 75 * math.sin(angle))
    finally:
        page.mouse.up()
    elapsed_ms = page.evaluate("() => window.qaResizeTiming")
    after = read_geometry(page, "right")
    (qa_artifact_dir / "timing.json").write_text(
        json.dumps({"visible_update_ms": elapsed_ms, "before": before, "after": after}),
        encoding="utf-8",
    )
    assert after["width"] > before["width"] + 10
    assert_anchored(before, [after])
    assert elapsed_ms is not None and elapsed_ms <= 100


@pytest.mark.parametrize("rotated_deck", [(37, "text")], indirect=True)
def test_rotated_text_minimum_width_keeps_anchor(authed_page: Page, rotated_deck):
    page = authed_page
    page.locator(EDITOR_ITEM).click()
    before = read_geometry(page, "right")
    frames = drag_width(page, 37, "right", -before["width"] * before["scale"] - 15)
    after = read_geometry(page, "right")
    assert 0 < after["width"] < before["width"]
    assert_anchored(before, [*frames, after])


@pytest.mark.parametrize("rotated_deck", [(37, "grouped")], indirect=True)
def test_grouped_rotated_text_resize_keeps_anchor(authed_page: Page, rotated_deck, qa_artifact_dir):
    page = authed_page
    group = f'#editorLayer #item_parent[data-id="{ITEM_ID + 10}"][data-inboard="1"]'
    box = page.locator(group).bounding_box()
    assert box is not None
    x = box["x"] + box["width"] * 0.5
    y = box["y"] + box["height"] * 0.5
    page.mouse.click(x, y)
    before = read_geometry(page, "right", group)
    text_before = read_geometry(page, "right")
    page.screenshot(path=qa_artifact_dir / "group-before.png")
    frames = drag_width(page, 0, "right", 56, selector=group)
    after = read_geometry(page, "right", group)
    text_after = read_geometry(page, "right")
    page.screenshot(path=qa_artifact_dir / "group-after.png")
    (qa_artifact_dir / "group-geometry.json").write_text(
        json.dumps({"before": before, "frames": frames, "after": after,
                    "text_before": text_before, "text_after": text_after}), encoding="utf-8",
    )
    assert after["width"] > before["width"] + 10
    assert_anchored(before, [*frames, after])
    assert text_after["width"] > text_before["width"]
    assert abs(text_after["angle"] - text_before["angle"]) <= 0.1


@pytest.mark.parametrize("rotated_deck", [(322, "text")], indirect=True)
def test_rotated_resize_releases_handle_on_blur_event(authed_page, rotated_deck, qa_artifact_dir):
    page = authed_page
    page.locator(EDITOR_ITEM).click()
    before = read_geometry(page, "right")
    handle = visible_handle(page, "right").bounding_box()
    assert handle is not None
    x = handle["x"] + handle["width"] / 2
    y = handle["y"] + handle["height"] / 2
    angle = math.radians(322)
    dx, dy = 70 * math.cos(angle), 70 * math.sin(angle)
    page.mouse.move(x, y)
    page.mouse.down()
    try:
        page.mouse.move(x + dx, y + dy, steps=4)
        # Headless переключает CDP target без события потери фокуса окна.
        # Проверяем обработчик приложения на DOM-событии отдельно от системного жеста.
        page.evaluate("() => window.dispatchEvent(new FocusEvent('blur'))")
        settled = read_geometry(page, "right")
        page.mouse.move(x + 2 * dx, y + 2 * dy, steps=4)
        unchanged = read_geometry(page, "right")
        (qa_artifact_dir / "blur.json").write_text(
            json.dumps({"event": "synthetic_blur", "before": before,
                        "settled": settled, "after": unchanged}), encoding="utf-8",
        )
        assert settled["width"] > before["width"] + 10
        assert abs(unchanged["width"] - settled["width"]) <= TOLERANCE
        assert_anchored(before, [settled, unchanged])
    finally:
        page.mouse.up()


def test_rotated_smart_repeat_text_remains_editable(
    authed_page, ui_base_url, api_client, auth_token, owned_presentation_factory,
):
    fixture = Path(__file__).parents[2] / "data/presentation_payloads/generation_smart_repeat.json"
    catalog = json.loads(fixture.read_text(encoding="utf-8"))["catalog"]
    slide = next(slide for slide in catalog if any(item.get("smartRepeat") for item in slide["items"]))
    group = next(item for item in slide["items"] if item.get("smartRepeat"))
    item = next(item for item in group["shape_container"] if item["type"] == "text")
    item.update(angle=37, transform="rotate(37deg)")
    presentation_id = owned_presentation_factory.create()
    payload = _format_painter_presentation_json()
    payload["slides"][0].update(
        items=slide["items"], itemCount=len(slide["items"]),
        maxLayer=max(entry["zIndex"] for entry in slide["items"]),
    )
    payload["maxId"] = max(entry["id"] for entry in slide["items"])
    payload["title"] = f"{owned_presentation_factory.namespace}-1"
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    page = authed_page
    open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")
    selector = f'#editorLayer #item_parent[data-id="{item["id"]}"][data-inboard="1"]'
    expect(page.locator(selector)).to_be_visible(timeout=15_000)
    wait_until_board_scaled(page, selector)
    box = page.locator(selector).bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.click(x, y)
    page.mouse.dblclick(x, y)
    before = read_geometry(page, "right", selector)
    drag_width(page, 37, "right", 50, selector=selector)
    after = read_geometry(page, "right", selector)
    assert abs(after["angle"] - 37) <= 0.1
    assert after["width"] > before["width"] + 10


def test_shape_resize_snap_and_alignment(
    authed_page, ui_base_url, api_client, auth_token, owned_presentation_factory,
):
    from tests.ui.test_editor_selection_font_curve import _bottom_alignment_button

    presentation_id = owned_presentation_factory.create()
    payload = _format_painter_presentation_json()
    payload["title"] = f"{owned_presentation_factory.namespace}-1"
    second_id = ITEM_ID + 1
    items = [
        _shape_item(id=ITEM_ID, left=320, top=310, width=240, height=140, zIndex=1),
        _shape_item(id=second_id, left=660, top=520, width=170, height=125, zIndex=2),
    ]
    payload["slides"][0].update(items=items, itemCount=2, maxLayer=2)
    payload["maxId"] = second_id
    set_presentation_json(api_client, auth_token, presentation_id, payload)

    page = authed_page
    open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")
    wait_until_board_scaled(page)
    first = page.locator(EDITOR_ITEM)
    second = page.locator(f'#editorLayer #item_parent[data-id="{second_id}"][data-inboard="1"]')
    before, target = first.bounding_box(), second.bounding_box()
    assert before is not None and target is not None
    first.click()
    drag_width(page, 0, "right", target["x"] - before["x"] - before["width"] - 2)
    after = first.bounding_box()
    assert after is not None
    assert abs(after["x"] + after["width"] - target["x"]) <= TOLERANCE

    second.click(modifiers=["Shift"])
    _bottom_alignment_button(page).click()
    first_aligned, second_aligned = first.bounding_box(), second.bounding_box()
    assert first_aligned is not None and second_aligned is not None
    assert abs(first_aligned["y"] + first_aligned["height"] -
               second_aligned["y"] - second_aligned["height"]) <= TOLERANCE


def _rotate_quarter_turn(page, selector, handle):
    box = page.locator(selector).bounding_box()
    assert box
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    handle.hover()
    knob = handle.locator('[class*="rotateIcon"]')
    knob.hover(timeout=5000)
    box = knob.bounding_box()
    assert box
    dx, dy = box["x"] + box["width"] / 2 - cx, box["y"] + box["height"] / 2 - cy
    initial, radius = math.atan2(dy, dx), math.hypot(dx, dy) + 2
    page.keyboard.down("Shift")
    try:
        page.mouse.down()
        try:
            for degrees in range(0, 91, 5):
                ray = initial + math.radians(degrees)
                page.mouse.move(cx + radius * math.cos(ray), cy + radius * math.sin(ray))
        finally:
            page.mouse.up()
    finally:
        page.keyboard.up("Shift")


def _settled_handle_center(handle):
    """После поворота панель ещё может двигаться поверх видимой ручки."""
    sample = handle.evaluate("""node => new Promise(resolve => {
        const started = performance.now();
        let previous, stable = 0;
        function frame() {
            const r = node.getBoundingClientRect();
            const x = Math.floor(r.x + r.width / 2), y = Math.floor(r.y + r.height / 2);
            const hit = document.elementFromPoint(x, y);
            const panel = document.querySelector('#editContent[aria-label="Text toolbar"]');
            const top = panel?.getBoundingClientRect().top;
            const free = node.contains(hit) && r.width > 0 && r.height > 0;
            const key = JSON.stringify([x, y, free, Math.round(top)]);
            stable = key === previous ? stable + 1 : 1;
            previous = key;
            if ((stable >= 4 && free) || performance.now() - started >= 5000)
                resolve({x, y, free, stable, target: hit?.id || hit?.tagName});
            else requestAnimationFrame(frame);
        }
        frame();
    })""")
    assert sample["free"] and sample["stable"] >= 4, f"Ручка не готова к захвату: {sample}"
    return sample["x"], sample["y"]


def _check_new_text_resize(layout_document, api_client, auth_token, qa_artifact_dir, *, by_mouse):
    from tests.ui.test_editor_history_regression import _create_main_text

    page, presentation_id, _, board = layout_document
    text = "Проверка ширины текстового блока"
    text_id = _create_main_text(page, text)
    selector = f'#editorLayer #item_parent[data-id="{text_id}"][data-inboard="1"]'
    wait_until_board_scaled(page, selector)
    page.locator('#editorLayer [class*="right_button"]:visible').click()
    panel = page.locator(".dropdown-side-menu:visible")
    angle = panel.locator('[title="Угол"] input')
    handle = page.locator('#resizer[data-testid="ew-resize"][class*="resize_right"]:visible')
    expect(handle).to_have_count(1)
    if by_mouse:
        _rotate_quarter_turn(page, selector, handle)
    else:
        angle.click()
        angle.press("ControlOrMeta+A")
        angle.press_sequentially("90")
        angle.press("Tab")
    expect(angle).to_have_value("90")

    page.mouse.move(*_settled_handle_center(handle), steps=10)
    x, y = _settled_handle_center(handle)
    page.mouse.move(x, y)
    before = read_geometry(page, "right", selector)
    assert abs(before["angle"] - 90) <= 0.1
    frames = []
    page.mouse.down()
    try:
        for distance in (13, 26, 39, 52, 65):
            page.mouse.move(x, y + distance, steps=3)
            page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
            frames.append(read_geometry(page, "right", selector))
    finally:
        page.mouse.up()
    page.evaluate("() => new Promise(done => requestAnimationFrame(done))")
    after = read_geometry(page, "right", selector)
    assert after["width"] > before["width"] + 10
    assert_anchored(before, [*frames, after])
    expect(angle).to_have_value("90")
    labels = panel.locator("div[title]").evaluate_all(
        "nodes => [...new Set(nodes.map(node => node.title).filter(Boolean))]"
    )
    page.locator('[class*="header-"] [class*="left-"] button[class*="Tertiary__noText-"]').click()
    page.wait_for_url("**/dashboard/presentations", timeout=60000)

    def read_item(payload):
        return next((item for slide in payload["slides"] for item in slide["items"]
                     if str(item["id"]) == str(text_id)), {})

    def saved(payload):
        item = read_item(payload)
        return (item.get("angle") == 90 and
                abs(float(item.get("width") or 0) - after["width"]) <= TOLERANCE)

    payload = wait_for_presentation_json(
        page, api_client, auth_token, presentation_id, saved, description="новый текст, размер и угол",
    )
    persisted = read_item(payload)
    page.locator(f'a[href*="presentation_id={presentation_id}"]').click()
    expect(board).to_contain_text(text, timeout=60000)
    wait_until_board_scaled(page, selector)
    reopened = read_geometry(page, "right", selector)
    evidence = {"before": before, "after": after, "reopened": reopened,
                "saved": {key: persisted.get(key) for key in ("left", "top", "width", "height", "angle")},
                "visible_property_labels": labels}
    (qa_artifact_dir / "new-text-geometry.json").write_text(json.dumps(evidence), encoding="utf-8")
    assert abs(reopened["angle"] - 90) <= 0.1
    assert abs(reopened["width"] - after["width"]) <= TOLERANCE
    # Открытие с закрытой панелью свойств может изменить экранный масштаб слайда.
    scale = after["board"][2] / reopened["board"][2]
    anchor = [after["board"][i] + (reopened["anchor"][i] - reopened["board"][i]) * scale
              for i in (0, 1)]
    assert_anchored(after, [dict(reopened, board=after["board"], anchor=anchor)])


def test_new_text_resize_keeps_sidebar_angle_and_saved_geometry(
    layout_document, api_client, auth_token, qa_artifact_dir,
):
    _check_new_text_resize(layout_document, api_client, auth_token, qa_artifact_dir, by_mouse=False)


def test_new_text_resize_after_canvas_rotation_and_release(
    layout_document, api_client, auth_token, qa_artifact_dir,
):
    _check_new_text_resize(layout_document, api_client, auth_token, qa_artifact_dir, by_mouse=True)
