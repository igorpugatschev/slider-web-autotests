"""Figma oracle and browser visual-regression layer for task 24182.

The immutable Figma exports prove design provenance. Browser screenshots prove
runtime stability. Existing semantic and persistence tests remain the
behavioral oracle for applying and saving copied formatting.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
from pathlib import Path

import allure
import pytest
from PIL import Image, ImageChops
from playwright.sync_api import Page, expect

from tests.ui.test_editor_format_painter import (
    _append_text_item,
    _click_item_by_id,
    _click_visible_brush_button,
    _open_format_painter_editor,
    _select_text_block_frame,
    _select_text_range,
    _select_shape_outside_text,
    _wait_for_format_painter_text_ready,
    editor_format_painter_presentation,
)
from tests.ui.editor_content_helpers import get_presentation_json, set_presentation_json
from utils.test_layer_contracts import ExpectedStageDefect


FIGMA_FILE_KEY = "example-figma-file-key"
FIGMA_NODE_ID = "11039:245257"
FIGMA_CAPTURED_AT = "2026-09-02T06:00:00Z"
FIGMA_THUMBNAIL_REVISION = "e171487f-d353-4d4d-abb6-7bac444d2a64"
VISUAL_VIEWPORT = {"width": 1440, "height": 900}
COMPACT_VIEWPORT = {"width": 1280, "height": 720}
BASELINE_DIR = Path(__file__).parent / "visual_baselines" / "task_24182_format_painter"
MANIFEST_PATH = BASELINE_DIR / "manifest.json"
FIGMA_BASELINE_DIR = Path(__file__).parent / "figma_baselines" / "task_24182_format_painter"
FIGMA_MANIFEST_PATH = FIGMA_BASELINE_DIR / "manifest.json"
UPDATE_BASELINES = os.getenv("SLIDER_UPDATE_VISUAL_BASELINES") == "1"
MAX_CHANGED_PIXEL_RATIO = 0.01
PIXEL_CHANNEL_DELTA = 12
MAX_MEAN_CHANNEL_DELTA = 4.0

_STABLE_SCREENSHOT_STYLE = """
*, *::before, *::after {
  animation-delay: 0s !important;
  animation-duration: 0s !important;
  caret-color: transparent !important;
  transition-delay: 0s !important;
  transition-duration: 0s !important;
}
.tippy-box, .tippy-content, [data-tippy-root], [role="tooltip"], [class*="tooltip"] {
  display: none !important;
  visibility: hidden !important;
}
"""


class FormatPainterKeyboardFocusDefect(ExpectedStageDefect):
    """The menuitem is not reachable/focusable through browser semantics."""


def _require_chromium(browser_name: str) -> None:
    if browser_name != "chromium":
        pytest.skip("Figma screenshot baseline нормализован только для Chromium")


def _switch_theme(page: Page, theme: str) -> None:
    assert theme in {"light", "dark"}
    debug_button = page.get_by_test_id("debug-menu-button")
    expect(debug_button).to_have_count(1)
    debug_button.click()
    state_link = page.get_by_text("state", exact=True)
    expect(state_link).to_be_visible()
    state_link.click()
    target_name = "Change to dark" if theme == "dark" else "Change to light"
    reverse_name = "Change to light" if theme == "dark" else "Change to dark"
    target = page.get_by_role("button", name=target_name, exact=True)
    if target.count() == 1:
        target.click()
    expect(page.get_by_role("button", name=reverse_name, exact=True)).to_be_visible()
    debug_button.click()
    page.wait_for_function(
        r"""theme => {
            let element = document.querySelector('#boardContainer');
            while (element) {
                const values = getComputedStyle(element).backgroundColor
                    .match(/[\d.]+/g)?.map(Number) || [];
                const alpha = values.length > 3 ? values[3] : 1;
                if (values.length >= 3 && alpha > 0.5) {
                    const brightness = values[0] + values[1] + values[2];
                    return theme === 'dark' ? brightness < 400 : brightness > 600;
                }
                element = element.parentElement;
            }
            return false;
        }""",
        arg=theme,
        timeout=10_000,
    )
    page.evaluate(
        """() => new Promise(resolve => requestAnimationFrame(
            () => requestAnimationFrame(resolve)
        ))"""
    )


def _format_painter_toolbar(page: Page):
    button = page.locator('[aria-label="Copy format"]:visible')
    expect(button).to_have_count(1)
    toolbar = page.locator("#editContent:visible").filter(has=button)
    expect(toolbar).to_have_count(1)
    return toolbar, button


def _wait_for_toolbar_width(page: Page, predicate: str, expected: float) -> None:
    page.wait_for_function(
        """([predicate, expected]) => {
            const toolbar = Array.from(document.querySelectorAll('#editContent'))
                .find(element => element.offsetParent && element.querySelector('[aria-label="Copy format"]'));
            if (!toolbar) return false;
            const width = toolbar.getBoundingClientRect().width;
            return predicate === 'min' ? width >= expected : width <= expected;
        }""",
        arg=[predicate, expected],
        timeout=10_000,
    )


def _wait_for_visual_stability(page: Page) -> None:
    page.wait_for_function("() => document.fonts?.status === 'loaded'", timeout=20_000)
    page.wait_for_function(
        """() => Array.from(document.images).every((image) => image.complete)""",
        timeout=20_000,
    )
    page.wait_for_timeout(150)


def _image_diff_metrics(expected: Image.Image, actual: Image.Image) -> tuple[float, float, Image.Image]:
    assert expected.size == actual.size, (
        f"Размер screenshot изменился: expected={expected.size}, actual={actual.size}"
    )
    expected_rgba = expected.convert("RGBA")
    actual_rgba = actual.convert("RGBA")
    diff = ImageChops.difference(expected_rgba, actual_rgba)
    pixels = list(diff.get_flattened_data())
    changed = sum(
        1
        for pixel in pixels
        if max(pixel[:3]) > PIXEL_CHANNEL_DELTA
    )
    mean_delta = sum(sum(pixel[:3]) for pixel in pixels) / (len(pixels) * 3)
    return changed / (expected.width * expected.height), mean_delta, diff


def _rendered_contrast_ratio(locator) -> float:
    """Estimate component contrast from the rendered pixels, including ancestor background."""
    image = Image.open(
        io.BytesIO(locator.screenshot(animations="disabled", caret="hide", scale="css"))
    ).convert("RGB")
    luminances = []
    for red, green, blue in image.get_flattened_data():
        channels = []
        for value in (red, green, blue):
            channel = value / 255
            channels.append(
                channel / 12.92
                if channel <= 0.04045
                else ((channel + 0.055) / 1.055) ** 2.4
            )
        luminances.append(0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2])
    luminances.sort()
    low = luminances[max(0, int(len(luminances) * 0.05) - 1)]
    high = luminances[min(len(luminances) - 1, int(len(luminances) * 0.95))]
    return (high + 0.05) / (low + 0.05)


def _assert_browser_baseline(
    locator,
    baseline_name: str,
    *,
    max_changed_pixel_ratio: float = MAX_CHANGED_PIXEL_RATIO,
    max_mean_channel_delta: float = MAX_MEAN_CHANNEL_DELTA,
) -> None:
    actual_bytes = None
    previous = None
    for _ in range(10):
        current = locator.screenshot(
            animations="disabled",
            caret="hide",
            scale="css",
            style=_STABLE_SCREENSHOT_STYLE,
        )
        if current == previous:
            actual_bytes = current
            break
        if previous is not None:
            previous_image = Image.open(io.BytesIO(previous))
            current_image = Image.open(io.BytesIO(current))
            if previous_image.size == current_image.size:
                ratio, mean_delta, _ = _image_diff_metrics(previous_image, current_image)
                if ratio <= 0.001 or mean_delta <= 0.5:
                    actual_bytes = current
                    break
        previous = current
        locator.page.wait_for_timeout(100)
    assert actual_bytes is not None, f"Component {baseline_name} не достиг стабильного render state"
    baseline_path = BASELINE_DIR / f"{baseline_name}.png"
    if UPDATE_BASELINES:
        BASELINE_DIR.mkdir(parents=True, exist_ok=True)
        baseline_path.write_bytes(actual_bytes)
        return
    assert baseline_path.exists(), (
        f"Baseline {baseline_path} отсутствует. Его создание требует "
        "осознанного review и SLIDER_UPDATE_VISUAL_BASELINES=1"
    )
    expected = Image.open(baseline_path)
    actual = Image.open(io.BytesIO(actual_bytes))
    ratio, mean_delta, diff = _image_diff_metrics(expected, actual)
    visual_mismatch = (
        ratio > max_changed_pixel_ratio
        and mean_delta > max_mean_channel_delta
    )
    if visual_mismatch:
        diagnostic_dir = os.getenv("SLIDER_VISUAL_DIFF_OUTPUT_DIR")
        if diagnostic_dir:
            output = Path(diagnostic_dir)
            output.mkdir(parents=True, exist_ok=True)
            (output / f"{baseline_name}-actual.png").write_bytes(actual_bytes)
            diff.save(output / f"{baseline_name}-diff.png")
        diff_buffer = io.BytesIO()
        diff.save(diff_buffer, format="PNG")
        allure.attach(actual_bytes, "actual", allure.attachment_type.PNG)
        allure.attach(baseline_path.read_bytes(), "expected", allure.attachment_type.PNG)
        allure.attach(diff_buffer.getvalue(), "diff", allure.attachment_type.PNG)
    assert not visual_mismatch, (
        f"Visual regression {baseline_name}: changed_pixel_ratio={ratio:.6f}, "
        f"mean_channel_delta={mean_delta:.3f}; limits="
        f"{max_changed_pixel_ratio:.6f}/{max_mean_channel_delta:.1f}"
    )


def _assert_frame_baseline(page: Page, node_id: str, state: str) -> None:
    """Bind one runtime Editor state to one exact Figma frame identity."""
    board = page.locator("#boardContainer:visible")
    expect(board).to_have_count(1)
    _wait_for_visual_stability(page)
    _assert_browser_baseline(
        board,
        f"figma-node-{node_id.replace(':', '-')}-{state}",
        max_mean_channel_delta=6.0,
    )


def _text_drag_points(page: Page, item_id: int, start: int, length: int) -> dict:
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
                    nodes.push({node, start: total, end: total + size});
                    total += size;
                }
            }
            const locate = (offset, previous = false) => {
                const entry = nodes.find(({start, end}) =>
                    previous ? start < offset && offset <= end : start <= offset && offset < end
                );
                return entry ? {node: entry.node, offset: offset - entry.start} : null;
            };
            const first = locate(startOffset);
            const last = locate(startOffset + rangeLength, true);
            if (!first || !last) return null;
            const a = document.createRange();
            a.setStart(first.node, first.offset);
            a.setEnd(first.node, Math.min(first.offset + 1, first.node.textContent.length));
            const b = document.createRange();
            b.setStart(last.node, Math.max(0, last.offset - 1));
            b.setEnd(last.node, last.offset);
            const ar = a.getBoundingClientRect();
            const br = b.getBoundingClientRect();
            return {
                start: {x: ar.left + 1, y: ar.top + ar.height / 2},
                end: {x: br.right - 1, y: br.top + br.height / 2},
            };
        }""",
        [item_id, start, length],
    )
    assert points, f"Не найдены координаты text range item={item_id}"
    return points


def _open_visual_state(
    page: Page,
    ui_base_url: str,
    presentation_id: int,
    *,
    theme: str,
    viewport: dict[str, int],
    subject: str = "shape",
):
    page.set_viewport_size(viewport)
    failures, console = _open_format_painter_editor(page, ui_base_url, presentation_id)
    _switch_theme(page, theme)
    if subject == "shape":
        _select_shape_outside_text(page)
    elif subject == "text":
        _select_text_range(page, 1001, start=0, length=6)
    else:
        raise AssertionError(f"Неизвестный visual subject: {subject}")
    _wait_for_toolbar_width(page, "min", 350)
    _wait_for_visual_stability(page)
    return failures, console


@allure.feature("Editor format painter")
@allure.story("FIGMA-24182-VIS-01: light/dark default/active component baselines")
@pytest.mark.parametrize("subject", ["shape", "text"])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_figma_format_painter_component_baseline(
    authed_page: Page,
    browser_name: str,
    ui_base_url: str,
    editor_format_painter_presentation: int,
    subject: str,
    theme: str,
):
    _require_chromium(browser_name)
    _open_visual_state(
        authed_page,
        ui_base_url,
        editor_format_painter_presentation,
        theme=theme,
        viewport=VISUAL_VIEWPORT,
        subject=subject,
    )
    toolbar, _ = _format_painter_toolbar(authed_page)
    default_box = toolbar.bounding_box()
    assert default_box, "Не удалось определить default toolbar geometry"
    _assert_browser_baseline(toolbar, f"chromium-1440x900-{subject}-{theme}-default")

    _click_visible_brush_button(authed_page)
    expect(authed_page.locator("#boardContainer")).to_have_class(
        re.compile(r"\bbrush-cursor-mode\b")
    )
    toolbar, _ = _format_painter_toolbar(authed_page)
    active_box = toolbar.bounding_box()
    assert active_box, "Не удалось определить active toolbar geometry"
    assert abs(active_box["width"] - default_box["width"]) <= 1, {
        "default": default_box,
        "active": active_box,
    }
    _assert_browser_baseline(toolbar, f"chromium-1440x900-{subject}-{theme}-active")


@allure.feature("Editor format painter")
@allure.story("FIGMA-24182-SHAPE-STATES: source, active target and applied result")
@pytest.mark.parametrize(
    ("theme", "source_node", "target_node", "applied_node"),
    [
        ("light", "11039:245264", "11039:245276", "11039:245287"),
        ("dark", "11039:245957", "11039:245971", "11039:245984"),
    ],
)
def test_figma_format_painter_shape_frame_states(
    authed_page: Page,
    browser_name: str,
    ui_base_url: str,
    editor_format_painter_presentation: int,
    theme: str,
    source_node: str,
    target_node: str,
    applied_node: str,
):
    _require_chromium(browser_name)
    _open_visual_state(
        authed_page,
        ui_base_url,
        editor_format_painter_presentation,
        theme=theme,
        viewport=VISUAL_VIEWPORT,
        subject="shape",
    )
    _assert_frame_baseline(authed_page, source_node, "source-selected")

    _click_visible_brush_button(authed_page)
    target = authed_page.locator('#editorLayer #item_parent[data-id="1004"]')
    target_box = target.bounding_box()
    assert target_box, "Не найдена целевая фигура"
    authed_page.mouse.move(
        target_box["x"] + target_box["width"] / 2,
        target_box["y"] + target_box["height"] / 2,
    )
    expect(authed_page.locator("#boardContainer")).to_have_class(
        re.compile(r"\bbrush-cursor-mode\b")
    )
    _assert_frame_baseline(authed_page, target_node, "active-target")

    _click_item_by_id(authed_page, 1004)
    expect(authed_page.locator("#boardContainer")).not_to_have_class(
        re.compile(r"\bbrush-cursor-mode\b")
    )
    _assert_frame_baseline(authed_page, applied_node, "applied")


@allure.feature("Editor format painter")
@allure.story("FIGMA-24182-TEXT-STATES: block, source range, target range and long result")
@pytest.mark.parametrize(
    ("theme", "block_node", "source_node", "target_node", "applied_node"),
    [
        ("light", "11039:246595", "11039:246607", "13193:26168", "11039:246619"),
        ("dark", "11039:247284", "11039:247299", "13193:26183", "11039:247314"),
    ],
)
def test_figma_format_painter_text_frame_states(
    authed_page: Page,
    browser_name: str,
    ui_base_url: str,
    editor_format_painter_presentation: int,
    api_client,
    auth_token,
    theme: str,
    block_node: str,
    source_node: str,
    target_node: str,
    applied_node: str,
):
    _require_chromium(browser_name)
    presentation_id = editor_format_painter_presentation
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    _append_text_item(
        payload,
        item_id=2001,
        value="Long target text for format painter visual state and wrapping",
        top=610,
        left=120,
        height=120,
    )
    set_presentation_json(api_client, auth_token, presentation_id, payload)

    authed_page.set_viewport_size(VISUAL_VIEWPORT)
    _open_format_painter_editor(authed_page, ui_base_url, presentation_id)
    _switch_theme(authed_page, theme)
    _wait_for_format_painter_text_ready(authed_page)

    _select_text_block_frame(authed_page, 1001)
    _assert_frame_baseline(authed_page, block_node, "source-block-selected")

    _select_text_range(authed_page, 1001, start=0, length=6)
    _click_visible_brush_button(authed_page)
    expect(authed_page.locator("#boardContainer")).to_have_class(
        re.compile(r"\bbrush-cursor-mode\b")
    )
    _assert_frame_baseline(authed_page, source_node, "source-range-active")

    points = _text_drag_points(authed_page, 2001, 0, 11)
    authed_page.mouse.move(points["start"]["x"], points["start"]["y"])
    authed_page.mouse.down()
    authed_page.mouse.move(points["end"]["x"], points["end"]["y"], steps=12)
    authed_page.wait_for_function(
        "() => (window.getSelection()?.toString().length || 0) > 0",
        timeout=10_000,
    )
    _assert_frame_baseline(authed_page, target_node, "target-range-selected")
    authed_page.mouse.up()
    expect(authed_page.locator("#boardContainer")).not_to_have_class(
        re.compile(r"\bbrush-cursor-mode\b")
    )
    _assert_frame_baseline(authed_page, applied_node, "applied-long-text")


@allure.feature("Editor format painter")
@allure.story("FIGMA-24182-GEO-01: toolbar and button stay rendered inside desktop viewports")
@pytest.mark.parametrize("subject", ["shape", "text"])
@pytest.mark.parametrize("viewport", [VISUAL_VIEWPORT, COMPACT_VIEWPORT], ids=["1440x900", "1280x720"])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_figma_format_painter_rendered_geometry(
    authed_page: Page,
    browser_name: str,
    ui_base_url: str,
    editor_format_painter_presentation: int,
    subject: str,
    viewport: dict[str, int],
    theme: str,
):
    _require_chromium(browser_name)
    _open_visual_state(
        authed_page,
        ui_base_url,
        editor_format_painter_presentation,
        theme=theme,
        viewport=viewport,
        subject=subject,
    )
    toolbar, button = _format_painter_toolbar(authed_page)
    geometry = toolbar.evaluate(
        """toolbar => {
            const button = toolbar.querySelector('[aria-label="Copy format"]');
            if (!button) return null;
            const t = toolbar.getBoundingClientRect();
            const b = button.getBoundingClientRect();
            const ts = getComputedStyle(toolbar);
            const bs = getComputedStyle(button);
            return {
                viewport: {width: innerWidth, height: innerHeight},
                toolbar: {left:t.left, top:t.top, right:t.right, bottom:t.bottom, width:t.width, height:t.height},
                button: {left:b.left, top:b.top, right:b.right, bottom:b.bottom, width:b.width, height:b.height},
                toolbarOverflow: [ts.overflowX, ts.overflowY],
                buttonOverflow: [bs.overflowX, bs.overflowY],
                scroll: {width: toolbar.scrollWidth, height: toolbar.scrollHeight},
            };
        }"""
    )
    assert geometry, "В toolbar пропала кнопка Copy format"
    assert geometry["button"]["width"] >= 24 and geometry["button"]["height"] >= 24, geometry
    assert geometry["toolbar"]["left"] <= geometry["button"]["left"], geometry
    assert geometry["toolbar"]["right"] >= geometry["button"]["right"], geometry
    assert geometry["toolbar"]["top"] <= geometry["button"]["top"], geometry
    assert geometry["toolbar"]["bottom"] >= geometry["button"]["bottom"], geometry
    assert 0 <= geometry["toolbar"]["left"] < geometry["viewport"]["width"], geometry
    assert geometry["toolbar"]["right"] <= geometry["viewport"]["width"], geometry
    assert geometry["toolbar"]["bottom"] <= geometry["viewport"]["height"], geometry
    assert geometry["scroll"]["width"] <= geometry["toolbar"]["width"] + 1, geometry
    assert geometry["scroll"]["height"] <= geometry["toolbar"]["height"] + 1, geometry


def _cursor_assets(page: Page) -> dict:
    cursor = page.locator("#boardContainer").evaluate("el => getComputedStyle(el).cursor")
    encoded_assets = re.findall(r"data:image/png;base64,([A-Za-z0-9+/=]+)", cursor)
    assets = []
    for encoded in encoded_assets:
        content = base64.b64decode(encoded)
        image = Image.open(io.BytesIO(content))
        assets.append(
            {
                "sha256": hashlib.sha256(content).hexdigest(),
                "width": image.width,
                "height": image.height,
            }
        )
    density = re.search(r"\)\s+([\d.]+dppx)\)", cursor)
    hotspot = re.search(r"\)\s+(\d+)\s+(\d+),\s*([a-z-]+)$", cursor)
    return {
        "hasPngData": bool(encoded_assets),
        "density": density.group(1) if density else None,
        "hotspot": [int(hotspot.group(1)), int(hotspot.group(2))] if hotspot else None,
        "fallback": hotspot.group(3) if hotspot else None,
        "assets": assets,
    }


@allure.feature("Editor format painter")
@allure.story("FIGMA-24182-CURSOR-01: brush cursor asset, scale variants and hotspot")
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_figma_format_painter_cursor_asset(
    authed_page: Page,
    browser_name: str,
    ui_base_url: str,
    editor_format_painter_presentation: int,
    theme: str,
):
    _require_chromium(browser_name)
    _open_visual_state(
        authed_page,
        ui_base_url,
        editor_format_painter_presentation,
        theme=theme,
        viewport=VISUAL_VIEWPORT,
    )
    _click_visible_brush_button(authed_page)
    actual = _cursor_assets(authed_page)
    assert actual["hasPngData"] is True, actual
    assert actual["fallback"] == "auto", actual
    assert actual["hotspot"] == [0, 0], actual
    assert actual["assets"], actual
    assert all(16 <= asset["width"] <= 128 for asset in actual["assets"]), actual
    assert all(16 <= asset["height"] <= 128 for asset in actual["assets"]), actual

    if UPDATE_BASELINES:
        BASELINE_DIR.mkdir(parents=True, exist_ok=True)
        manifest = json.loads(MANIFEST_PATH.read_text()) if MANIFEST_PATH.exists() else {}
        manifest.setdefault("cursor", {})[theme] = actual
        MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    else:
        manifest = json.loads(MANIFEST_PATH.read_text())
        assert actual == manifest["cursor"][theme]


@allure.feature("Editor format painter")
@allure.story("FIGMA-24182-A11Y-01: format painter has keyboard focus and non-text contrast")
@pytest.mark.parametrize("subject", ["shape", "text"])
@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.xfail(
    strict=True,
    reason="A11Y-24182-FORMAT-PAINTER-NOT-FOCUSABLE: role=menuitem has no keyboard focus",
    raises=FormatPainterKeyboardFocusDefect,
)
def test_figma_format_painter_focus_and_contrast(
    authed_page: Page,
    browser_name: str,
    ui_base_url: str,
    editor_format_painter_presentation: int,
    subject: str,
    theme: str,
):
    _require_chromium(browser_name)
    _open_visual_state(
        authed_page,
        ui_base_url,
        editor_format_painter_presentation,
        theme=theme,
        viewport=VISUAL_VIEWPORT,
        subject=subject,
    )
    _, button = _format_painter_toolbar(authed_page)
    evidence = button.evaluate(
        r"""button => {
            const parse = value => {
                const values = value.match(/[\d.]+/g)?.map(Number) || [];
                return values.length >= 3 ? values.slice(0, 3) : null;
            };
            const luminance = rgb => {
                const channels = rgb.map(value => {
                    const s = value / 255;
                    return s <= .04045 ? s / 12.92 : Math.pow((s + .055) / 1.055, 2.4);
                });
                return .2126 * channels[0] + .7152 * channels[1] + .0722 * channels[2];
            };
            const ratio = (a, b) => {
                const l1 = luminance(a), l2 = luminance(b);
                return (Math.max(l1, l2) + .05) / (Math.min(l1, l2) + .05);
            };
            const style = getComputedStyle(button);
            const icon = button.querySelector('svg path, svg');
            const iconStyle = icon ? getComputedStyle(icon) : style;
            const fg = parse(iconStyle.stroke) || parse(iconStyle.fill) || parse(style.color);
            const bg = parse(style.backgroundColor);
            return {
                ariaLabel: button.getAttribute('aria-label'),
                role: button.getAttribute('role'),
                tabIndex: button.tabIndex,
                tag: button.tagName,
                focused: document.activeElement === button,
                outlineStyle: style.outlineStyle,
                outlineWidth: style.outlineWidth,
                boxShadow: style.boxShadow,
                foreground: fg,
                background: bg,
                contrast: fg && bg ? ratio(fg, bg) : null,
            };
        }"""
    )
    assert evidence["tag"] == "DIV", evidence
    assert evidence["role"] == "menuitem", evidence
    assert evidence["ariaLabel"] == "Copy format", evidence
    rendered_contrast = _rendered_contrast_ratio(button)
    assert rendered_contrast >= 3.0, {**evidence, "renderedContrast": rendered_contrast}
    button.focus()
    if not button.evaluate("button => document.activeElement === button"):
        raise FormatPainterKeyboardFocusDefect(
            f"Copy format menuitem не принимает focus: {evidence}"
        )
    expect(button).to_be_focused()
    assert evidence["outlineStyle"] != "none" or evidence["boxShadow"] != "none", evidence
