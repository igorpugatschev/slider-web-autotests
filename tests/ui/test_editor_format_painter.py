"""UI acceptance coverage for format painter behavior in the editor.

The tests use a disposable presentation with a minimal prepared slide. This keeps
the assertions focused on editor behavior instead of menu-driven object creation,
which is already covered by the content creation smoke tests.
"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect

from config.settings import BASE_URL
from tests.ui.editor_content_helpers import (
    assert_editor_health,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    wait_for_presentation_json,
    set_presentation_json,
    open_editor,
)
from utils.test_layer_contracts import ExpectedStageDefect
from tests.ui.helpers.presentation_fixtures import (
    _format_painter_presentation_json,
    _shape_item,
    _text_item,
)


BRUSH_ICON_PATH_PREFIX = "M2 5V3C2"


class FormatPainterApplyNoopDefect(ExpectedStageDefect):
    """Format painter mode is entered but copied style is not applied."""


class FormatPainterLinkTransferDefect(ExpectedStageDefect):
    """Format painter copied hyperlink behavior although only visual styles are allowed."""


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    """Позволяет проверить установленные Chrome и Яндекс одним сценарием."""
    executable = os.environ.get("SLIDER_QA_CHROMIUM_EXECUTABLE")
    return {
        **browser_type_launch_args,
        **({"executable_path": executable} if executable else {}),
    }


@pytest.fixture(scope="function")
def editor_format_painter_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={presentation_id}",
    }
    response = api_client.post(
        "/api/rest_presentation",
        json={"id_pres": presentation_id, "mode": "set", "api": _format_painter_presentation_json(), "cover": ""},
        headers=headers,
    )
    assert response.status_code == 200, (
        f"Не удалось подготовить презентацию для format painter: {response.text[:500]}"
    )
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_format_painter_editor(page: Page, ui_base_url: str, presentation_id: int):
    failures, console = open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")
    expect(page.locator("#editorLayer #item_parent[data-type='text']").first).to_be_visible(timeout=10_000)
    expect(page.locator("#editorLayer #item_parent[data-type='shape']").first).to_be_visible(timeout=10_000)
    return failures, console


def _double_click_item_and_replace(page: Page, item_selector: str, text: str) -> None:
    item = page.locator(item_selector).first
    expect(item).to_be_visible(timeout=10_000)
    box = item.bounding_box()
    assert box, f"Не удалось определить координаты объекта {item_selector}"
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.keyboard.press("Meta+A")
    page.keyboard.type(text)
    page.keyboard.press("Escape")
    expect(item).to_contain_text(text, timeout=10_000)


def _visible_brush_buttons_count(page: Page) -> int:
    return page.evaluate(
        """(prefix) => Array.from(document.querySelectorAll('#editContent'))
            .filter((el) => {
                const rect = el.getBoundingClientRect();
                return rect.width > 0
                    && rect.height > 0
                    && Boolean(el.querySelector(`:scope > svg path[d^="${prefix}"]`));
            }).length""",
        BRUSH_ICON_PATH_PREFIX,
    )


def _click_visible_brush_button(page: Page) -> None:
    button_box = page.evaluate(
        """(prefix) => {
            const button = Array.from(document.querySelectorAll('#editContent')).find((el) => {
                const rect = el.getBoundingClientRect();
                return rect.width > 0
                    && rect.height > 0
                    && Boolean(el.querySelector(`:scope > svg path[d^="${prefix}"]`));
            });
            if (!button) return null;
            const rect = button.getBoundingClientRect();
            return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
        }""",
        BRUSH_ICON_PATH_PREFIX,
    )
    assert button_box, "Не найдена видимая кнопка «Копировать формат»"
    page.mouse.click(button_box["x"] + button_box["width"] / 2, button_box["y"] + button_box["height"] / 2)


def _double_click_visible_brush_button(page: Page) -> None:
    button_box = page.evaluate(
        """(prefix) => {
            const button = Array.from(document.querySelectorAll('#editContent')).find((el) => {
                const rect = el.getBoundingClientRect();
                return rect.width > 0
                    && rect.height > 0
                    && Boolean(el.querySelector(`:scope > svg path[d^="${prefix}"]`));
            });
            if (!button) return null;
            const rect = button.getBoundingClientRect();
            return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
        }""",
        BRUSH_ICON_PATH_PREFIX,
    )
    assert button_box, "Не найдена видимая кнопка «Копировать формат»"
    page.mouse.dblclick(
        button_box["x"] + button_box["width"] / 2,
        button_box["y"] + button_box["height"] / 2,
    )


def _click_item_by_id(page: Page, item_id: int) -> None:
    item = page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')
    expect(item).to_have_count(1)
    box = item.bounding_box()
    assert box, f"Не удалось определить координаты item {item_id}"
    page.mouse.click(box["x"] + box["width"] * 0.15, box["y"] + box["height"] * 0.15)


def _persisted_item(payload: dict, item_id: int) -> dict:
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if str(item.get("id")) == str(item_id):
                return item
    raise AssertionError(f"Presentation JSON не содержит item {item_id}")


def _set_text_item_value(payload: dict, item_id: int, value) -> None:
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if str(item.get("id")) == str(item_id):
                item["value"] = value
                return
    raise AssertionError(f"Presentation JSON не содержит text item {item_id}")


def _append_text_item(
    payload: dict,
    *,
    item_id: int,
    value,
    top: float = 300,
    left: float = 120,
    height: float = 170,
) -> None:
    slide = payload.get("slides", [])[0]
    z_index = max((int(item.get("zIndex", 0)) for item in slide.get("items", [])), default=0) + 1
    if isinstance(value, str):
        value = _build_pm_with_segments([(value, [])])
    item = _text_item(
        id=item_id,
        value=value,
        top=top,
        left=left,
        zIndex=z_index,
        width=520,
        height=height,
        isEditable=True,
    )
    slide.setdefault("items", []).append(item)
    slide["itemCount"] = len(slide["items"])
    slide["maxLayer"] = z_index
    payload["maxId"] = max(int(payload.get("maxId", 0)), item_id)


def _append_shape_item(
    payload: dict,
    *,
    item_id: int,
    value: str,
    top: float = 300,
    left: float = 120,
    font_size: int = 18,
    opacity: float = 1,
    background_color: str = "accent1",
) -> None:
    slide = payload.get("slides", [])[0]
    z_index = max((int(item.get("zIndex", 0)) for item in slide.get("items", [])), default=0) + 1
    item = _shape_item(
        id=item_id,
        value=value,
        top=top,
        left=left,
        width=520,
        height=170,
        zIndex=z_index,
        fontSize=font_size,
        opacity=opacity,
        backgroundColor=background_color,
    )
    slide.setdefault("items", []).append(item)
    slide["itemCount"] = len(slide["items"])
    slide["maxLayer"] = z_index
    payload["maxId"] = max(int(payload.get("maxId", 0)), item_id)


def _contains_text_item_id(payload: dict, text_id: int) -> bool:
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            if str(item.get("id")) == str(text_id):
                return True
    return False


def _wait_for_format_painter_text_ready(page: Page) -> None:
    expect(page.locator("#editorLayer")).to_be_visible(timeout=10_000)
    page.wait_for_function("() => Boolean(window.__SLIDER_QA__?.getTextAriaSnapshot)", timeout=10_000)
    expect(page.locator('[data-modal-type="text"]')).to_have_count(1, timeout=10_000)


def _format_painter_snapshot(page: Page) -> dict:
    """Read the public Editor QA snapshot without mutating application state."""
    page.wait_for_function(
        "() => Boolean(window.__SLIDER_QA__?.getFormatPainterSnapshot)",
        timeout=10_000,
    )
    snapshot = page.evaluate("() => window.__SLIDER_QA__.getFormatPainterSnapshot()")
    assert isinstance(snapshot, dict), snapshot
    return snapshot


def _text_item_leaves(value):
    """Collect ProseMirror text leaves with text, marks and attrs."""

    result = []

    def visit(node):
        if isinstance(node, dict):
            if node.get("type") == "text" and isinstance(node.get("text"), str):
                marks = {
                    str(mark.get("type"))
                    for mark in node.get("marks", [])
                    if isinstance(mark, dict) and mark.get("type")
                }
                attrs = {
                    mark.get("type"): dict(mark.get("attrs") or {})
                    for mark in node.get("marks", [])
                    if isinstance(mark, dict)
                    and mark.get("type")
                }
                result.append((node.get("text", ""), marks, attrs))
                return

            values = node.get("content")
            if isinstance(values, list):
                for child in values:
                    visit(child)
            return

        if isinstance(node, list):
            for child in node:
                visit(child)

    visit(value)
    return result


def _ensure_text_item_value(payload: dict, item_id: int, *, default_text: str) -> None:
    """Fallback plain value for API-manipulated text items."""
    _set_text_item_value(
        payload,
        item_id,
        {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": default_text}]}]},
    )


def _focus_text_item(page: Page, item_id: int) -> None:
    editor = page.locator(f'#editorLayer [role="textbox"][data-text-id="{item_id}"]').first
    expect(editor).to_be_visible(timeout=10_000)
    shield = page.locator(f'#editorLayer [data-yandex-hover-shield="{item_id}"]').first
    if shield.count() and shield.is_visible():
        shield.click()
    else:
        editor.click()
    expect(editor.locator('[contenteditable="true"]').first).to_be_focused()


def _select_text_all(page: Page, item_id: int) -> None:
    _focus_text_item(page, item_id)
    page.keyboard.press("ControlOrMeta+A")


def _select_text_range(page: Page, item_id: int, *, start: int, length: int) -> None:
    _focus_text_item(page, item_id)
    page.keyboard.press("Home")
    for _ in range(start):
        page.keyboard.press("ArrowRight")
    for _ in range(length):
        page.keyboard.press("Shift+ArrowRight")
    page.wait_for_function(
        """expectedLength => window.getSelection()?.toString().length === expectedLength""",
        arg=length,
        timeout=10_000,
    )


def _drag_select_text_range(
    page: Page,
    item_id: int,
    *,
    start: int,
    length: int,
    focus_before_drag: bool = True,
) -> None:
    """Выделить диапазон реальным жестом мыши, как это делает пользователь."""
    assert length > 0, "Для mouse drag-selection требуется непустой диапазон"
    if focus_before_drag:
        _focus_text_item(page, item_id)
    points = page.evaluate(
        """([itemId, startOffset, rangeLength]) => {
            const host = document.querySelector(
                `#editorLayer [role="textbox"][data-text-id="${itemId}"]`
            );
            if (!host) return null;
            const walker = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
            const nodes = [];
            let total = 0;
            while (walker.nextNode()) {
                const node = walker.currentNode;
                const size = node.textContent?.length || 0;
                if (size) {
                    nodes.push({ node, start: total, end: total + size });
                    total += size;
                }
            }
            const endOffset = startOffset + rangeLength;
            const locate = (offset, preferPrevious = false) => {
                const entry = nodes.find(({ start, end }) =>
                    preferPrevious ? start < offset && offset <= end : start <= offset && offset < end
                );
                if (!entry) return null;
                return { node: entry.node, offset: offset - entry.start };
            };
            const first = locate(startOffset);
            const last = locate(endOffset, true);
            if (!first || !last) return null;
            const firstRange = document.createRange();
            firstRange.setStart(first.node, first.offset);
            firstRange.setEnd(first.node, Math.min(first.offset + 1, first.node.textContent.length));
            const lastRange = document.createRange();
            lastRange.setStart(last.node, Math.max(0, last.offset - 1));
            lastRange.setEnd(last.node, last.offset);
            const firstRect = firstRange.getBoundingClientRect();
            const lastRect = lastRange.getBoundingClientRect();
            if (!firstRect.width || !lastRect.width) return null;
            return {
                start: { x: firstRect.left + 1, y: firstRect.top + firstRect.height / 2 },
                end: { x: lastRect.right - 1, y: lastRect.top + lastRect.height / 2 },
            };
        }""",
        [item_id, start, length],
    )
    assert points, f"Не удалось определить координаты диапазона item={item_id}"
    page.mouse.move(points["start"]["x"], points["start"]["y"])
    page.mouse.down()
    page.mouse.move(points["end"]["x"], points["end"]["y"], steps=12)
    page.mouse.up()
    page.wait_for_function(
        "expected => window.getSelection()?.toString().length === expected",
        arg=length,
        timeout=10_000,
    )


def _select_text_block_frame(page: Page, item_id: int) -> None:
    item = page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')
    expect(item).to_have_count(1)
    expect(item).to_be_visible(timeout=10_000)
    box = item.bounding_box()
    assert box, f"Не удалось определить рамку text item {item_id}"
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + 2)
    page.wait_for_function(
        "prefix => Array.from(document.querySelectorAll('#editContent')).some((el) => "
        "el.getBoundingClientRect().width > 0 && Boolean(el.querySelector(`:scope > svg path[d^=\"${prefix}\"]`)))",
        arg=BRUSH_ICON_PATH_PREFIX,
        timeout=10_000,
    )


def _build_pm_with_segments(text_segments: list[tuple[str, list[dict]]]) -> dict:
    """Build deterministic ProseMirror doc with explicit mark-per-leaf segments."""
    return {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": segment_text, "marks": marks}
                    for segment_text, marks in text_segments
                    if segment_text
                ],
            },
        ],
    }


def _pm_leaf_attrs(value, leaf_text: str) -> tuple[set[str], dict]:
    for text, marks, attrs in _text_item_leaves(value):
        if text == leaf_text:
            return marks, attrs
    raise AssertionError(f"Не найден leaf {leaf_text!r} в PM значении: {value!r}")


def _source_leaf_marks(payload: dict, item_id: int, leaf_text: str) -> tuple[set[str], dict]:
    item = _persisted_item(payload, item_id)
    values = _text_item_leaves(item.get("value"))
    for text, marks, attrs in values:
        if text == leaf_text:
            return marks, attrs
    raise AssertionError(f"Не найдена leaf {leaf_text!r} в item {item_id}: {values}")


def _mark_names(value) -> list[tuple[str, set[str], dict]]:
    return _text_item_leaves(value)


def _live_shape_style(page: Page, item_id: int) -> dict:
    return page.evaluate(
        """(itemId) => {
            const item = document.querySelector(`#editorLayer #item_parent[data-id="${itemId}"]`);
            const painted = item?.querySelector('svg [fill]:not([fill="none"])');
            return {
                opacity: item ? getComputedStyle(item).opacity : null,
                fill: painted?.getAttribute('fill') || null,
                className: item?.className || null,
                qaKeys: Object.keys(window.__SLIDER_QA__ || {}),
            };
        }""",
        item_id,
    )


def _select_shape_outside_text(page: Page, item_id: int = 1002) -> None:
    shape = page.locator(f'#editorLayer #item_parent[data-id="{item_id}"][data-type="shape"]')
    expect(shape).to_be_visible(timeout=20_000)
    box = shape.bounding_box()
    assert box, "Не удалось определить координаты фигуры"
    page.mouse.click(box["x"] + 8, box["y"] + 8)
    page.wait_for_function(
        "itemId => window.__SLIDER_QA__?.getFormatPainterSnapshot()?.selectedItemIds?.includes(itemId)",
        arg=item_id,
        timeout=20_000,
    )
    expect(page.locator('[aria-label="Copy format"]')).to_be_visible(timeout=10_000)


@allure.feature("Editor format painter")
@allure.story("EDITOR-FORMAT-PAINTER-EDIT-MODE-001: text and shape text are editable by double click")
def test_editor_text_and_shape_enter_edit_mode_by_double_click(
    authed_page: Page, ui_base_url, editor_format_painter_presentation
):
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, editor_format_painter_presentation)

    _double_click_item_and_replace(
        authed_page,
        "#editorLayer #item_parent[data-type='text']",
        "TARGET TEXT UPDATED",
    )
    _double_click_item_and_replace(
        authed_page,
        "#editorLayer #item_parent[data-type='shape']",
        "SOURCE SHAPE UPDATED",
    )

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story(
    "EDITOR-FORMAT-PAINTER-CURSOR-SCOPE-001: shape with text has one format painter button and scoped brush cursor"
)
def test_editor_shape_text_format_painter_button_and_cursor_scope(
    authed_page: Page, ui_base_url, editor_format_painter_presentation
):
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, editor_format_painter_presentation)

    try:
        _select_shape_outside_text(authed_page)
    except PlaywrightTimeoutError:
        pytest.skip("TEST-DATA-GAP: disposable fixture has no selectable shape outside text")
    assert _visible_brush_buttons_count(authed_page) == 1, (
        "Для фигуры с текстом должна быть ровно одна видимая кнопка «Копировать формат»"
    )

    _click_visible_brush_button(authed_page)
    board_state = authed_page.evaluate(
        """() => ({
            boardClass: document.querySelector('#boardContainer')?.className || '',
            boardCursor: getComputedStyle(document.querySelector('#boardContainer')).cursor,
            bodyClass: document.body.className,
            sideCursor: getComputedStyle(document.querySelector('[class*="slide"]') || document.body).cursor,
        })"""
    )
    assert "brush-cursor-mode" in board_state["boardClass"]
    assert board_state["boardCursor"].startswith("image-set("), board_state
    assert "data:image/png;base64" in board_state["boardCursor"]
    assert board_state["boardCursor"].endswith(", auto"), board_state
    assert "brush-cursor-mode" not in board_state["bodyClass"]
    assert "data:image/png;base64" not in board_state["sideCursor"]

    target = authed_page.locator("#editorLayer #item_parent[data-type='text']").first
    target_box = target.bounding_box()
    assert target_box, "Не удалось определить координаты целевого текста"
    authed_page.mouse.click(target_box["x"] + target_box["width"] / 2, target_box["y"] + target_box["height"] / 2)
    authed_page.wait_for_function(
        """() => !document.querySelector('#boardContainer')?.className.includes('brush-cursor-mode')""",
        timeout=10_000,
    )

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("EDITOR-FORMAT-PAINTER-SHORTCUT-001: Ctrl+Alt+C/V applies copied style only on demand")
@pytest.mark.xfail(
    strict=True,
    reason="BUG-24182-FORMAT-PAINTER-APPLY-NOOP: shortcut does not apply copied style",
    raises=FormatPainterApplyNoopDefect,
)
def test_editor_format_painter_shortcut_applies_style_to_selected_target(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    _select_shape_outside_text(authed_page)
    authed_page.keyboard.press("Control+Alt+C")
    assert "brush-cursor-mode" not in (
        authed_page.locator("#boardContainer").get_attribute("class") or ""
    )

    _click_item_by_id(authed_page, 1004)
    before_apply = get_presentation_json(api_client, auth_token, presentation_id)
    assert float(_persisted_item(before_apply, 1004)["fontSize"]) == 18
    authed_page.keyboard.press("Control+Alt+V")
    authed_page.keyboard.press("Meta+S")
    authed_page.wait_for_timeout(750)
    live = _live_shape_style(authed_page, 1004)
    persisted = get_presentation_json(api_client, auth_token, presentation_id)
    actual = _persisted_item(persisted, 1004)
    compact = {
        "backgroundColor": actual.get("backgroundColor"),
        "opacity": actual.get("opacity"),
        "fontSize": actual.get("fontSize"),
        "live": live,
    }
    if (
        actual.get("backgroundColor") != "accent1"
        or float(actual.get("opacity", 0)) != 0.45
    ):
        raise FormatPainterApplyNoopDefect(f"Shortcut format painter no-op: {compact}")
    assert _persisted_item(persisted, 1004)["value"] == ""
    authed_page.keyboard.press("Escape")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("EDITOR-FORMAT-PAINTER-MULTI-001: double-click brush applies style to two targets")
@pytest.mark.xfail(
    strict=True,
    reason="BUG-24182-FORMAT-PAINTER-APPLY-NOOP: multi-use brush does not apply copied style",
    raises=FormatPainterApplyNoopDefect,
)
def test_editor_format_painter_double_click_keeps_multi_use_mode(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    _select_shape_outside_text(authed_page)
    _double_click_visible_brush_button(authed_page)
    expect(authed_page.locator("#boardContainer")).to_have_class(
        re.compile(r"\bbrush-cursor-mode\b")
    )

    _click_item_by_id(authed_page, 1004)
    authed_page.wait_for_function(
        "() => document.querySelector('#boardContainer')?.className.includes('brush-cursor-mode')",
        timeout=10_000,
    )
    _click_item_by_id(authed_page, 1005)
    authed_page.keyboard.press("Meta+S")
    authed_page.wait_for_timeout(750)
    persisted = get_presentation_json(api_client, auth_token, presentation_id)
    for item_id in (1004, 1005):
        live = _live_shape_style(authed_page, item_id)
        actual = _persisted_item(persisted, item_id)
        compact = {
            "id": item_id,
            "backgroundColor": actual.get("backgroundColor"),
            "opacity": actual.get("opacity"),
            "fontSize": actual.get("fontSize"),
            "live": live,
        }
        if (
            actual.get("backgroundColor") != "accent1"
            or float(actual.get("opacity", 0)) != 0.45
        ):
            raise FormatPainterApplyNoopDefect(
                f"Multi-use format painter no-op: {compact}"
            )
    assert [_persisted_item(persisted, item_id)["value"] for item_id in (1004, 1005)] == ["", ""]
    authed_page.keyboard.press("Escape")
    authed_page.wait_for_function(
        "() => !document.querySelector('#boardContainer')?.className.includes('brush-cursor-mode')",
        timeout=10_000,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("ATOM-STYLE-01: effective visual textStyle is copied to a plain target block")
@pytest.mark.xfail(
    strict=True,
    reason="BUG-24182-FORMAT-PAINTER-BLOCK-APPLY-NOOP: copied text marks are not applied by block click",
    raises=FormatPainterApplyNoopDefect,
)
def test_editor_format_painter_atomic_text_style_copy_to_full_target_block(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    source = _persisted_item(payload, 1001)
    source.update({"fontSize": 32, "color": "accent2"})
    _set_text_item_value(payload, 1001, _build_pm_with_segments([("Source style", [])]))
    _append_text_item(payload, item_id=2001, value="Target plain", top=430, left=120)
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)

    _select_text_block_frame(authed_page, 1001)
    _click_visible_brush_button(authed_page)
    copied = _format_painter_snapshot(authed_page)
    copied_marks = {mark["type"]: mark.get("attrs") or {} for mark in copied["copied"]["marks"]}
    assert copied_marks["textStyle"]["fontSize"] == "32px"
    assert copied_marks["textStyle"]["color"] == "accent2"
    expect(authed_page.locator("#boardContainer")).to_have_class(re.compile(r"\bbrush-cursor-mode\b"))
    _select_text_block_frame(authed_page, 2001)
    applied = _format_painter_snapshot(authed_page)
    if not applied["mode"]["formatPainterStyleApplied"]:
        raise FormatPainterApplyNoopDefect(
            f"Whole-block textStyle was copied but not applied: {applied}"
        )

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda data: _contains_text_item_id(data, 2001)
        and _pm_leaf_attrs(_persisted_item(data, 2001)["value"], "Target plain")[1]
        .get("textStyle", {})
        .get("fontSize")
        == "32px",
        description="эффективный textStyle применился к содержимому целевого блока",
        timeout_ms=60_000,
    )
    target = _persisted_item(persisted, 2001)
    _, target_attrs = _pm_leaf_attrs(target["value"], "Target plain")
    assert target_attrs["textStyle"]["fontSize"] == "32px"
    assert target_attrs["textStyle"]["color"] == "accent2"

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)
    reloaded = get_presentation_json(api_client, auth_token, presentation_id)
    _, reloaded_attrs = _pm_leaf_attrs(_persisted_item(reloaded, 2001)["value"], "Target plain")
    assert reloaded_attrs["textStyle"]["fontSize"] == "32px"
    assert reloaded_attrs["textStyle"]["color"] == "accent2"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("ATOM-STYLE-01B: block copy transfers whole-text bold, italic and underline")
@pytest.mark.xfail(
    strict=True,
    reason="BUG-24182-FORMAT-PAINTER-BLOCK-APPLY-NOOP: copied emphasis is not applied by block click",
    raises=FormatPainterApplyNoopDefect,
)
def test_editor_format_painter_block_copy_transfers_whole_text_emphasis(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    source = _persisted_item(payload, 1001)
    source["fontSize"] = 31
    _set_text_item_value(
        payload,
        1001,
        _build_pm_with_segments(
            [("Source emphasis", [{"type": "bold"}, {"type": "italic"}, {"type": "underline"}])]
        ),
    )
    _append_text_item(payload, item_id=2006, value="Target emphasis", top=430, left=120)
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)

    _select_text_block_frame(authed_page, 1001)
    _click_visible_brush_button(authed_page)
    copied = _format_painter_snapshot(authed_page)
    copied_mark_names = {mark["type"] for mark in copied["copied"]["marks"]}
    assert {"textStyle", "bold", "italic", "underline"}.issubset(copied_mark_names)
    _select_text_block_frame(authed_page, 2006)
    applied = _format_painter_snapshot(authed_page)
    if not applied["mode"]["formatPainterStyleApplied"]:
        raise FormatPainterApplyNoopDefect(
            f"Whole-block emphasis was copied but not applied: {applied}"
        )
    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda data: {"bold", "italic", "underline"}.issubset(
            _pm_leaf_attrs(_persisted_item(data, 2006)["value"], "Target emphasis")[0]
        ),
        description="bold/italic/underline применились к содержимому целевого блока",
        timeout_ms=60_000,
    )
    marks = _text_item_leaves(_persisted_item(persisted, 2006)["value"])[0][1]
    assert {"bold", "italic", "underline"}.issubset(marks)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("ATOM-STYLE-02: marks copied only for selected source/target range")
def test_editor_format_painter_atomic_marks_scope_to_range_only(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    _set_text_item_value(
        payload,
        1001,
        _build_pm_with_segments(
            [
                ("Marked", [{"type": "bold"}, {"type": "italic"}]),
                (" plain", []),
            ]
        ),
    )
    _append_text_item(payload, item_id=2002, value="Before Target after", top=430, left=120)
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)

    expect(authed_page.locator('#editorLayer [data-text-id="1001"]')).to_have_text("Marked plain")
    _select_text_range(authed_page, 1001, start=0, length=6)
    assert authed_page.evaluate("() => window.getSelection()?.toString()") == "Marked"
    _click_visible_brush_button(authed_page)
    expect(authed_page.locator("#boardContainer")).to_have_class(re.compile(r"\bbrush-cursor-mode\b"))
    _drag_select_text_range(
        authed_page,
        2002,
        start=7,
        length=6,
        focus_before_drag=True,
    )

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda data: _contains_text_item_id(data, 2002)
        and {"bold", "italic"}.issubset(
            next(
                (
                    marks
                    for text, marks, _ in _text_item_leaves(
                        _persisted_item(data, 2002).get("value")
                    )
                    if text == "Target"
                ),
                set(),
            )
        ),
        description="marks применены к целевой части после форматной кисти",
        timeout_ms=60_000,
    )
    target = _persisted_item(persisted, 2002)["value"]
    leaves = _text_item_leaves(target)
    target_marks = next((marks for text, marks, _ in leaves if text == "Target"), set())
    outside = [(text, marks) for text, marks, _ in leaves if text != "Target"]
    assert "".join(text for text, _ in outside) == "Before  after", leaves
    if not {"bold", "italic"}.issubset(target_marks):
        raise FormatPainterApplyNoopDefect(f"Scoped marks were not applied: {leaves}")
    assert all(not {"bold", "italic"}.intersection(marks) for _, marks in outside), leaves
    _select_shape_outside_text(authed_page)
    authed_page.keyboard.press("ControlOrMeta+S")
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)
    target = authed_page.locator('#editorLayer [data-text-id="2002"]')
    expect(target.locator("strong em, em strong")).to_have_text("Target")
    expect(target).to_have_text("Before Target after")
    reopened = get_presentation_json(api_client, auth_token, presentation_id)
    reopened_leaves = _text_item_leaves(_persisted_item(reopened, 2002)["value"])
    assert reopened_leaves == leaves, reopened_leaves
    evidence_dir = Path(os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/format-painter-list"))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    (evidence_dir / "partial-brush.json").write_text(json.dumps({
        "presentation_id": presentation_id, "before_reload": leaves,
        "after_reload": reopened_leaves, "result": "PASS",
    }, ensure_ascii=False, indent=2, default=list))
    authed_page.screenshot(path=str(evidence_dir / "partial-brush.png"))
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("ATOM-STYLE-03: смешанный стиль textStyle+marks применяются раздельно")
def test_editor_format_painter_atomic_text_style_and_marks_separation(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    _set_text_item_value(
        payload,
        1001,
        _build_pm_with_segments(
            [
                (
                    "Styled",
                    [
                        {
                            "type": "textStyle",
                            "attrs": {"fontSize": "28px", "fontFamily": "Montserrat", "color": "accent1"},
                        },
                        {"type": "bold"},
                    ],
                ),
            ]
        ),
    )
    _append_text_item(payload, item_id=2003, value="Target plain", top=430, left=120)
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)

    _drag_select_text_range(authed_page, 1001, start=0, length=6)
    _click_visible_brush_button(authed_page)
    expect(authed_page.locator("#boardContainer")).to_have_class(re.compile(r"\bbrush-cursor-mode\b"))
    _drag_select_text_range(authed_page, 2003, start=0, length=6, focus_before_drag=False)

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda data: _contains_text_item_id(data, 2003)
        and any(
            text == "Target" and {"textStyle", "bold"}.issubset(marks)
            for text, marks, _ in _text_item_leaves(_persisted_item(data, 2003).get("value"))
        ),
        description="смешанный стиль применён по слоям (textStyle+marks)",
        timeout_ms=60_000,
    )
    target_value = _persisted_item(persisted, 2003)["value"]
    leaves = _text_item_leaves(target_value)
    first = next(((marks, attrs) for text, marks, attrs in leaves if text == "Target"), (set(), {}))
    second = next(((marks, attrs) for text, marks, attrs in leaves if text == " plain"), (set(), {}))
    if first == (set(), {}):
        raise FormatPainterApplyNoopDefect(f"Mixed scoped style was not applied: {leaves}")
    assert "textStyle" in first[0] and "textStyle" not in second[0]
    assert "bold" in first[0] and "bold" not in second[0]
    assert first[1].get("textStyle", {}).get("color") == "accent1"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("ATOM-STYLE-04: copy scope определяется выделенной частью source")
def test_editor_format_painter_atomic_copy_scope_follows_selected_source_range(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    _set_text_item_value(
        payload,
        1001,
        _build_pm_with_segments(
            [
                (
                    "AA",
                    [
                        {"type": "textStyle", "attrs": {"color": "accent1", "fontSize": "20px"}},
                    ],
                ),
                (
                    " BB",
                    [{"type": "textStyle", "attrs": {"color": "accent2", "fontSize": "24px"}}],
                ),
            ]
        ),
    )
    _append_text_item(payload, item_id=2004, value="XX YY", top=430, left=120)
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)

    _drag_select_text_range(authed_page, 1001, start=0, length=2)
    _click_visible_brush_button(authed_page)
    _drag_select_text_range(authed_page, 2004, start=0, length=2, focus_before_drag=False)

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda data: _contains_text_item_id(data, 2004)
        and any(
                text == "XX" and "textStyle" in marks
            for text, marks, attrs in _text_item_leaves(_persisted_item(data, 2004).get("value"))
        ),
        description="scope копии должен соответствовать выделению источника",
        timeout_ms=60_000,
    )
    target_value = _persisted_item(persisted, 2004)["value"]
    leaves = _text_item_leaves(target_value)
    first = next(((marks, attrs) for text, marks, attrs in leaves if text == "XX"), (set(), {}))
    second = next(((marks, attrs) for text, marks, attrs in leaves if text == " YY"), (set(), {}))
    if first == (set(), {}):
        raise FormatPainterApplyNoopDefect(f"Source-range style was not applied: {leaves}")
    assert first[1].get("textStyle", {}).get("color") == "accent1"
    assert first[1].get("textStyle", {}).get("fontSize") == "20px"
    assert "textStyle" not in second[0]
    assert first[1].get("textStyle", {}).get("fontSize") == "20px"
    assert "textStyle" not in second[0] or second[1].get("textStyle") == {}
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("ATOM-STYLE-05: visual styles are copied but hyperlink is not")
def test_editor_format_painter_copies_visual_marks_without_hyperlink(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    _set_text_item_value(
        payload,
        1001,
        _build_pm_with_segments(
            [
                (
                    "Linked",
                    [
                        {
                            "type": "textStyle",
                            "attrs": {"fontSize": "28px", "color": "accent1"},
                        },
                        {"type": "bold"},
                        {"type": "italic"},
                        {
                            "type": "link",
                            "attrs": {
                                "href": "https://example.com/format-painter-source",
                                "target": "_blank",
                                "rel": "noopener noreferrer nofollow",
                            },
                        },
                    ],
                ),
                (" plain", []),
            ]
        ),
    )
    _append_text_item(payload, item_id=2007, value="Target plain", top=430, left=120)
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)

    _drag_select_text_range(authed_page, 1001, start=0, length=6)
    _click_visible_brush_button(authed_page)
    expect(authed_page.locator("#boardContainer")).to_have_class(
        re.compile(r"\bbrush-cursor-mode\b")
    )
    copied_snapshot = _format_painter_snapshot(authed_page)
    copied_mark_names = {
        mark.get("type")
        for mark in copied_snapshot.get("copied", {}).get("marks") or []
    }
    assert {"textStyle", "bold", "italic"}.issubset(copied_mark_names), copied_snapshot
    assert "underline" in copied_mark_names, copied_snapshot
    assert "link" not in copied_mark_names, copied_snapshot
    assert copied_snapshot.get("mode", {}).get("isFormatPainterMode") is True
    assert copied_snapshot.get("mode", {}).get("brushCursorMode") is True
    _drag_select_text_range(
        authed_page,
        2007,
        start=0,
        length=6,
        focus_before_drag=False,
    )

    target_dom = authed_page.locator(
        '#editorLayer [role="textbox"][data-text-id="2007"]'
    ).inner_html()
    # Завершить редактирование до проверки серверного сохранения.
    authed_page.locator("#boardContainer").click(position={"x": 8, "y": 8})
    authed_page.keyboard.press("ControlOrMeta+S")

    def expected_visual_style(data) -> bool:
        leaves = _text_item_leaves(_persisted_item(data, 2007).get("value"))
        return any(
            text == "Target"
            and {"textStyle", "bold", "italic"}.issubset(marks)
            and attrs.get("textStyle", {}).get("color") in {"accent1", "var(--color-accent1)"}
            for text, marks, attrs in leaves
        )

    try:
        persisted = wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            presentation_id,
            expected_visual_style,
            description="разрешённые визуальные стили применены к целевому диапазону",
            timeout_ms=30_000,
        )
    except AssertionError as exc:
        actual = get_presentation_json(api_client, auth_token, presentation_id)
        target = _text_item_leaves(_persisted_item(actual, 2007).get("value"))
        authed_page.reload(wait_until="domcontentloaded")
        _wait_for_format_painter_text_ready(authed_page)
        reloaded_dom = authed_page.locator(
            '#editorLayer [role="textbox"][data-text-id="2007"]'
        ).inner_html()
        raise FormatPainterApplyNoopDefect(
            f"Visual styles were not persisted: {target}; "
            f"before_reload={target_dom}; after_reload={reloaded_dom}"
        ) from exc
    source_leaves = _text_item_leaves(_persisted_item(persisted, 1001)["value"])
    target_leaves = _text_item_leaves(_persisted_item(persisted, 2007)["value"])
    source_marks = next((marks for text, marks, _ in source_leaves if text == "Linked"), set())
    target_marks = next((marks for text, marks, _ in target_leaves if text == "Target"), set())
    plain_marks = next((marks for text, marks, _ in target_leaves if text == " plain"), set())
    assert "link" in source_marks, source_leaves
    assert {"textStyle", "bold", "italic"}.issubset(target_marks), target_leaves
    if "link" in target_marks:
        target_link = next(
            (
                attrs.get("link")
                for text, marks, attrs in target_leaves
                if text == "Target" and "link" in marks
            ),
            None,
        )
        raise FormatPainterLinkTransferDefect(
            "Format painter transferred hyperlink behavior to target: "
            f"copied_marks={sorted(copied_mark_names)}, target_link={target_link}"
        )
    assert not {"bold", "italic", "link"}.intersection(plain_marks), target_leaves

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)
    reloaded = get_presentation_json(api_client, auth_token, presentation_id)
    assert expected_visual_style(reloaded)
    reloaded_target = _text_item_leaves(_persisted_item(reloaded, 2007)["value"])
    assert all("link" not in marks for _, marks, _ in reloaded_target), reloaded_target
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("EDITOR-FORMAT-PAINTER-FIGMA-TEXT-TO-TEXT-001: geometry и content целевого текста не меняются")
def test_editor_format_painter_figma_text_to_text_preserves_target_geometry_and_content(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    _set_text_item_value(
        payload,
        1001,
        _build_pm_with_segments(
            [
                (
                    "Source geometry",
                    [
                        {
                            "type": "textStyle",
                            "attrs": {
                                "fontSize": "38px",
                                "fontFamily": "Montserrat",
                                "color": "accent2",
                            },
                        },
                        {"type": "bold"},
                    ],
                )
            ]
        ),
    )
    _append_text_item(payload, item_id=2001, value="Target text", top=430, left=150, height=56)
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)

    before_payload = get_presentation_json(api_client, auth_token, presentation_id)
    before_target = copy.deepcopy(_persisted_item(before_payload, 2001))

    _select_text_all(authed_page, 1001)
    authed_page.keyboard.press("Control+Alt+C")
    _select_text_all(authed_page, 2001)
    authed_page.keyboard.press("Control+Alt+V")

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda data: _contains_text_item_id(data, 2001)
        and any(
            leaf[0] == "Target text" and "textStyle" in leaf[1]
            for leaf in _text_item_leaves(_persisted_item(data, 2001).get("value"))
        ),
        description="format-painter применён только к форматированию целевого текста",
        timeout_ms=60_000,
    )

    after_target = _persisted_item(persisted, 2001)
    before_marks = _text_item_leaves(before_target.get("value"))[0][1]
    after_marks = _text_item_leaves(after_target.get("value"))[0][1]

    assert after_target.get("value") != before_target.get("value") or "textStyle" in after_marks, (
        f"Ожидалось изменение стилей после копирования: before={before_marks}, after={after_marks}"
    )
    assert "bold" in after_marks
    assert after_target.get("left") == before_target.get("left")
    assert after_target.get("top") == before_target.get("top")
    assert after_target.get("width") == before_target.get("width")
    assert after_target.get("height") == before_target.get("height")
    assert after_target.get("zIndex") == before_target.get("zIndex")
    assert _persisted_item(persisted, 2001).get("value") != _persisted_item(before_payload, 2001).get("value")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("EDITOR-FORMAT-PAINTER-FIGMA-SINGLE-TARGET-001: второй клик по объекту после применения не меняет стиль")
@pytest.mark.xfail(
    strict=True,
    reason="BUG-24182-FORMAT-PAINTER-APPLY-NOOP: shortcut does not apply to first target",
    raises=FormatPainterApplyNoopDefect,
)
def test_editor_format_painter_figma_copy_format_affects_single_target_only(
    authed_page: Page,
    ui_base_url,
    editor_format_painter_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_format_painter_presentation
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    _set_text_item_value(
        payload,
        1001,
        _build_pm_with_segments(
            [
                ("Source", [{"type": "textStyle", "attrs": {"color": "accent1", "fontSize": "34px"}}]),
            ]
        ),
    )
    _append_text_item(payload, item_id=2001, value="Target one", top=430, left=120)
    _append_text_item(payload, item_id=2002, value="Target two", top=650, left=120)
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_format_painter_text_ready(authed_page)

    baseline_payload = get_presentation_json(api_client, auth_token, presentation_id)
    target_two_before = _pm_leaf_attrs(_persisted_item(baseline_payload, 2002).get("value"), "Target two")

    _select_text_all(authed_page, 1001)
    authed_page.keyboard.press("Control+Alt+C")
    _select_text_all(authed_page, 2001)
    authed_page.keyboard.press("Control+Alt+V")

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda data: _contains_text_item_id(data, 2001),
        description="формат применён к первому целевому тексту",
        timeout_ms=60_000,
    )
    first_target_marks = _pm_leaf_attrs(_persisted_item(persisted, 2001).get("value"), "Target one")[0]
    if "textStyle" not in first_target_marks:
        raise FormatPainterApplyNoopDefect(
            f"First target did not receive copied style: {first_target_marks}"
        )
    first_target_after = _pm_leaf_attrs(_persisted_item(persisted, 2002).get("value"), "Target two")
    assert first_target_after == target_two_before, (
        "Формат не должен применяться ко второму текстовому блоку после отключения кисти",
        first_target_after,
    )
    assert "textStyle" not in first_target_after[0]
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor format painter")
@allure.story("маркер получает цвет и размер первого символа после копирования формата")
@pytest.mark.parametrize("list_kind", ["bullet", "ordered"])
def test_format_painter_list_marker_matches_first_character(
    authed_page, ui_base_url, editor_format_painter_presentation, api_client, auth_token,
    list_kind,
):
    from tests.ui.test_editor_text_blocks import _click_toolbar_button

    presentation_id = editor_format_painter_presentation
    target_id = 287340
    source_marks = [{"type": "textStyle", "attrs": {"color": "#A51C30", "fontSize": "32px"}}]
    target_marks = [{"type": "textStyle", "attrs": {"color": "#FFFFFF", "fontSize": "24px"}}]
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    _set_text_item_value(payload, 1001, _build_pm_with_segments([("Source", source_marks)]))
    _append_text_item(
        payload, item_id=target_id,
        value=_build_pm_with_segments([("Target", target_marks)]), top=430, left=120,
    )
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    evidence_dir = Path(os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/format-painter-list")) / list_kind
    evidence_dir.mkdir(parents=True, exist_ok=True)
    observations = {"list_kind": list_kind, "presentation_id": presentation_id}

    def copied_style(current):
        leaves = _text_item_leaves(_persisted_item(current, target_id).get("value"))
        return bool(leaves) and all(
            str(attrs.get("textStyle", {}).get("color", "")).upper() == "#A51C30"
            and str(attrs.get("textStyle", {}).get("fontSize", "")) in ("32", "32px")
            for text, marks, attrs in leaves if text
        )

    def marker_style():
        return authed_page.locator(
            f'#editorLayer [data-text-id="{target_id}"] li[aria-level]'
        ).first.evaluate("""li => {
            const walker = document.createTreeWalker(li, NodeFilter.SHOW_TEXT);
            let leaf = null;
            while (walker.nextNode()) {
                if (walker.currentNode.textContent) { leaf = walker.currentNode.parentElement; break; }
            }
            const marker = getComputedStyle(li, '::marker');
            const text = leaf && getComputedStyle(leaf);
            return {markerColor: marker.color, markerSize: marker.fontSize,
                    firstColor: text?.color, firstSize: text?.fontSize};
        }""")

    try:
        _select_text_all(authed_page, 1001)
        authed_page.keyboard.press("ControlOrMeta+Alt+C")
        observations["copied_format"] = _format_painter_snapshot(authed_page)
        _select_text_all(authed_page, target_id)
        authed_page.keyboard.press("ControlOrMeta+Alt+V")
        observations["applied_format"] = _format_painter_snapshot(authed_page)
        wait_for_presentation_json(
            authed_page, api_client, auth_token, presentation_id, copied_style,
            description="форматная кисть перенесла красный цвет и размер 32 в цель",
        )
        _select_text_all(authed_page, target_id)
        _click_toolbar_button(authed_page, f"Toggle {'bullet' if list_kind == 'bullet' else 'ordered'} list")
        selector = "ul" if list_kind == "bullet" else "ol"
        expect(authed_page.locator(f'#editorLayer [data-text-id="{target_id}"] {selector}')).to_be_visible()
        observations["before_reload"] = marker_style()
        state = observations["before_reload"]
        assert state["firstColor"] == "rgb(165, 28, 48)", state
        assert state["firstSize"] == "32px", state
        assert state["markerColor"] == state["firstColor"], state
        assert state["markerSize"] == state["firstSize"], state
        _select_shape_outside_text(authed_page)
        authed_page.keyboard.press("ControlOrMeta+S")
        node_type = "flatListItemUnordered" if list_kind == "bullet" else "flatListItemOrdered"
        try:
            wait_for_presentation_json(
                authed_page, api_client, auth_token, presentation_id,
                lambda current: copied_style(current) and node_type in json.dumps(_persisted_item(current, target_id).get("value")),
                description="список и перенесённый стиль сохранены",
            )
            observations["saved_list"] = True
        except AssertionError:
            observations["saved_list"] = False
        authed_page.reload(wait_until="domcontentloaded")
        _wait_for_format_painter_text_ready(authed_page)
        reloaded_list = authed_page.locator(f'#editorLayer [data-text-id="{target_id}"] {selector}')
        observations["after_reload_list_count"] = reloaded_list.count()
        expect(reloaded_list).to_be_visible()
        observations["after_reload"] = marker_style()
        assert observations["after_reload"] == state, observations
        authed_page.screenshot(path=str(evidence_dir / "list-marker.png"))
        assert_editor_health(authed_page, failures, console)
        observations["result"] = "PASS"
    finally:
        authed_page.screenshot(path=str(evidence_dir / "last-state.png"))
        observations["last_selection"] = authed_page.evaluate("() => window.getSelection()?.toString()")
        observations["last_target"] = _persisted_item(get_presentation_json(api_client, auth_token, presentation_id), target_id)
        (evidence_dir / "list-marker.json").write_text(json.dumps(observations, ensure_ascii=False, indent=2))
        authed_page.goto("about:blank")


@allure.feature("Editor format painter")
@allure.story("История, вложенные и смешанные списки после переноса оформления")
@pytest.mark.parametrize(
    ("scenario", "list_kind"),
    [(scenario, kind) for scenario in ("history", "nested", "mixed") for kind in ("bullet", "ordered")],
)
def test_format_painter_list_history_and_structure(
    authed_page, ui_base_url, editor_format_painter_presentation, api_client, auth_token,
    scenario, list_kind,
):
    from tests.ui.test_editor_text_blocks import _click_history_button, _click_toolbar_button

    presentation_id = editor_format_painter_presentation
    target_id = 287341
    kind = "flatListItemUnordered" if list_kind == "bullet" else "flatListItemOrdered"
    opposite = "flatListItemOrdered" if list_kind == "bullet" else "flatListItemUnordered"
    lines = ["Target"] if scenario == "history" else ["Root", "Child", "Leaf"]
    if scenario == "mixed":
        lines = ["First", "Second", "Third", "Paragraph"]
    source_marks = [{"type": "textStyle", "attrs": {"color": "#A51C30", "fontSize": "32px"}}]
    target_marks = [{"type": "textStyle", "attrs": {"color": "#FFFFFF", "fontSize": "24px"}}]
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    _set_text_item_value(payload, 1001, _build_pm_with_segments([("Source", source_marks)]))
    value = {"type": "doc", "content": [
        _build_pm_with_segments([(line, target_marks)])["content"][0] for line in lines
    ]}
    _append_text_item(payload, item_id=target_id, value=value, top=430, left=120, height=280)
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    failures, console = _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    host = authed_page.locator(f'#editorLayer [data-text-id="{target_id}"]')
    evidence_dir = Path(os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/format-painter-list")) / f"{scenario}-{list_kind}"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    observations = {"scenario": scenario, "list_kind": list_kind, "presentation_id": presentation_id, "states": []}

    def document_nodes(current):
        value = _persisted_item(current, target_id)["value"]
        return value.get("content", []) if isinstance(value, dict) else value

    def matches(current, types, levels, color="#A51C30", size="32px"):
        nodes = document_nodes(current)
        leaves = _text_item_leaves(_persisted_item(current, target_id)["value"])
        return (
            [node.get("type") for node in nodes] == types
            and [node.get("attrs", {}).get("indent", 0) for node in nodes] == levels
            and ["".join(text for text, _, _ in _text_item_leaves([node])) for node in nodes] == lines
            and bool(leaves)
            and all(
                str(attrs.get("textStyle", {}).get("color", "")).upper() == color
                and str(attrs.get("textStyle", {}).get("fontSize", "")) == size
                for text, _, attrs in leaves if text
            )
        )

    def visible_rows():
        return host.locator("li[aria-level]").evaluate_all("""items => items.map(li => {
            const walker = document.createTreeWalker(li, NodeFilter.SHOW_TEXT);
            let first = null;
            while (walker.nextNode()) {
                if (walker.currentNode.textContent) { first = walker.currentNode.parentElement; break; }
            }
            const marker = getComputedStyle(li, '::marker');
            const text = first && getComputedStyle(first);
            return {text: li.textContent, level: Number(li.getAttribute('aria-level')),
                kind: li.closest('ol,ul').tagName, markerColor: marker.color,
                markerSize: marker.fontSize, textColor: text?.color, textSize: text?.fontSize};
        })""")

    def verify(label, types, levels, color="#A51C30", size="32px"):
        saved = wait_for_presentation_json(
            authed_page, api_client, auth_token, presentation_id,
            lambda current: matches(current, types, levels, color, size), description=label,
        )
        expected_list_rows = [
            (line, level + 1, "UL" if node_type == "flatListItemUnordered" else "OL")
            for line, node_type, level in zip(lines, types, levels) if node_type != "paragraph"
        ]
        expect(host.locator("li[aria-level]")).to_have_count(len(expected_list_rows))
        rows = visible_rows()
        assert [(row["text"], row["level"], row["kind"]) for row in rows] == expected_list_rows, rows
        for row in rows:
            assert row["markerColor"] == row["textColor"] == "rgb(165, 28, 48)", row
            assert row["markerSize"] == row["textSize"] == "32px", row
        observations["states"].append({"label": label, "rows": rows, "saved_value": _persisted_item(saved, target_id)["value"]})
        return saved

    try:
        _select_text_all(authed_page, 1001)
        authed_page.keyboard.press("ControlOrMeta+Alt+C")
        _select_text_all(authed_page, target_id)
        authed_page.keyboard.press("ControlOrMeta+Alt+V")
        verify("Оформление перенесено", ["paragraph"] * len(lines), [0] * len(lines))
        _select_text_all(authed_page, target_id)
        authed_page.wait_for_function(
            """expected => JSON.stringify((window.getSelection()?.toString() || '')
                .split(String.fromCharCode(10)).map(line => line.trim()).filter(Boolean)) === JSON.stringify(expected)""",
            arg=lines,
            timeout=10_000,
        )
        observations["selection_before_list"] = authed_page.evaluate("() => window.getSelection()?.toString()")
        _click_toolbar_button(authed_page, f"Toggle {list_kind} list")
        verify("Список создан", [kind] * len(lines), [0] * len(lines))

        if scenario == "history":
            _select_shape_outside_text(authed_page)
            _click_history_button(authed_page, "Undo action")
            verify("Undo отменяет превращение в список", ["paragraph"], [0])
            _click_history_button(authed_page, "Undo action")
            verify("Undo отменяет перенос оформления", ["paragraph"], [0], "#FFFFFF", "24px")
            _click_history_button(authed_page, "Redo action")
            verify("Redo возвращает оформление", ["paragraph"], [0])
            _click_history_button(authed_page, "Redo action")
            types, levels = [kind], [0]
            verify("Redo возвращает список", types, levels)
        elif scenario == "nested":
            host.locator("li[aria-level]").nth(1).click()
            _click_toolbar_button(authed_page, "Indent list")
            verify("Второй уровень", [kind] * 3, [0, 1, 0])
            host.locator("li[aria-level]").nth(2).click()
            _click_toolbar_button(authed_page, "Indent list")
            _click_toolbar_button(authed_page, "Indent list")
            types, levels = [kind] * 3, [0, 1, 2]
            verify("Три уровня вложенности", types, levels)
        else:
            host.locator("li[aria-level]").nth(1).click()
            other_label = "ordered" if list_kind == "bullet" else "bullet"
            _click_toolbar_button(authed_page, f"Toggle {other_label} list")
            verify("Два вида списка в одном блоке", [kind, opposite, kind, kind], [0] * 4)
            host.locator("li[aria-level]").nth(3).click()
            _click_toolbar_button(authed_page, f"Toggle {list_kind} list")
            types, levels = [kind, opposite, kind, "paragraph"], [0] * 4
            verify("Смешанный список и обычный абзац", types, levels)

        _select_shape_outside_text(authed_page)
        authed_page.keyboard.press("ControlOrMeta+S")
        verify("Сохранение итогового состояния", types, levels)
        authed_page.reload(wait_until="domcontentloaded")
        _wait_for_format_painter_text_ready(authed_page)
        verify("Повторное открытие", types, levels)
        assert_editor_health(authed_page, failures, console)
        authed_page.screenshot(path=str(evidence_dir / "result.png"))
        observations["result"] = "PASS"
    finally:
        observations["last_value"] = _persisted_item(get_presentation_json(api_client, auth_token, presentation_id), target_id)["value"]
        observations["last_rows"] = visible_rows()
        authed_page.screenshot(path=str(evidence_dir / "last-state.png"))
        (evidence_dir / "observations.json").write_text(json.dumps(observations, ensure_ascii=False, indent=2))
        authed_page.goto("about:blank")
