"""Regression coverage for Slider AI editor text blocks.

This module is a product regression suite for the accepted text-block
behavior, not an acceptance suite tied to a delivery task. The tests use the
editor ARIA contract exposed
through roles, accessible names and `window.__SLIDER_QA__.getTextAriaSnapshot()`.
They cover the current highest-risk behavior now:
creation of all text block types, initial edit mode, saved click-to-edit model,
text toolbar state, list-aware copy-format visibility, link popover contracts,
inline tabulation prevention, paragraph tabulation, cross-block activation
boundaries, empty block cleanup, unsaved creation rollback, and
history/persistence after blur. Unsaved creation and saved text editing
intentionally use different history boundaries.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re

import allure
import pytest
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect

from scripts.targeted_profiles import load_profile_registry
from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_content_tool,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.test_editor_pdf_export_settings import _click_save_pdf
from utils.test_layer_contracts import ExpectedStageDefect
TEXT_BLOCKS_PROFILE = load_profile_registry()["text-blocks"]


def _open_style_settings(page: Page) -> None:
    target = page.get_by_text("Настройки стиля", exact=True).filter(visible=True)
    expect(target).to_have_count(1)
    target.click()


class FontSizeBoundaryDefect(ExpectedStageDefect):
    """Editor accepts a text font size outside the requirement range 1..400."""


class FourSpaceTabulationDefect(ExpectedStageDefect):
    """Four consecutive spaces remain literal instead of becoming tabulation."""


class CustomOrderedStartDefect(ExpectedStageDefect):
    """Custom ordered-list counters are lost when the hydrated list enters editing."""


class LinkDefaultColorDefect(ExpectedStageDefect):
    """A new whole-text link uses item color instead of theme background2."""


class ControlHoverSelectionDefect(ExpectedStageDefect):
    """Ctrl-hover does not select the whole text block content."""


class AltDragTextDefect(ExpectedStageDefect):
    """Alt-drag over text content neither moves it nor prevents editing."""


class CaretToolbarColorDefect(ExpectedStageDefect):
    """Color picker does not reflect the semantic color of the current caret run."""


class ListMarkerAlternationDefect(ExpectedStageDefect):
    """Nested list levels use the same visual marker type instead of alternating."""


class EmptyListCleanupDefect(ExpectedStageDefect):
    """Legacy placeholder for the former, now rejected, list-cleanup oracle."""


class FormatPainterNoopDefect(ExpectedStageDefect):
    """Format painter produced an unexpected bulk mutation for range/text copy semantics."""


TEXT_BLOCK_TYPES = (
    pytest.param("Заголовок", "title", "QA editor title", id="title"),
    pytest.param("Основной текст", "main", "QA editor main", id="main"),
    pytest.param("Маркированый список", "list_bullet", "QA editor bullet", id="bullet-list"),
    pytest.param("Нумерованый список", "list_number", "QA editor number", id="number-list"),
)

CREATE_TEXT_BLOCK_TYPES = (
    pytest.param("Заголовок", "title", "QA editor title", id="title"),
    pytest.param("Основной текст", "main", "QA editor main", id="main"),
    pytest.param("Маркированый список", "list_bullet", "QA editor bullet", id="bullet-list"),
    pytest.param("Нумерованый список", "list_number", "QA editor number", id="number-list"),
)

LIST_BLOCK_TYPES = (
    pytest.param("Маркированый список", "list_bullet", id="bullet-list"),
    pytest.param("Нумерованый список", "list_number", id="number-list"),
)

LIST_CLAMP_BLOCK_TYPES = (
    pytest.param("Нумерованый список", "list_number", id="number-list"),
)

LIST_SHIFT_TAB_BLOCK_TYPES = (
    pytest.param("Маркированый список", "list_bullet", id="bullet-list"),
    pytest.param("Нумерованый список", "list_number", id="number-list"),
)

LINK_SAVE_BLOCK_TYPES = (
    pytest.param(
        "Основной текст",
        "main",
        "HTTPS link",
        "https://example.com/text-block-regression",
        "example.com/text-block-regression",
        id="https",
    ),
    pytest.param(
        "Основной текст",
        "main",
        "Mail link",
        "mailto:qa@example.com",
        "mailto:qa@example.com",
        id="mailto",
    ),
    pytest.param(
        "Основной текст",
        "main",
        "Phone link",
        "tel:+79990000000",
        "tel:+79990000000",
        id="tel",
    ),
    pytest.param(
        "Основной текст",
        "main",
        "FTP link",
        "ftp://example.com/file.txt",
        "ftp://example.com/file.txt",
        id="ftp",
    ),
)

TEXT_TOOLBAR_EXPECTATIONS = (
    pytest.param(
        "Заголовок",
        "title",
        False,
        False,
        True,
        True,
        True,
        id="title",
    ),
    pytest.param("Основной текст", "main", False, False, True, True, True, id="main"),
    pytest.param("Маркированый список", "list_bullet", True, False, False, False, None, id="bullet-list"),
    pytest.param("Нумерованый список", "list_number", False, True, False, False, None, id="number-list"),
)

COPY_FORMAT_INLINE_LIST_BLOCK_TYPES = (
    pytest.param("Маркированый список", "list_bullet", id="bullet-list"),
)

LIST_TOOLBAR_INDENT_BLOCK_TYPES = (
    pytest.param("Нумерованый список", "list_number", id="number-list"),
)

LIST_EMPTY_ENTER_BLOCK_TYPES = (
    pytest.param("Маркированый список", "list_bullet", id="bullet-list"),
    pytest.param("Нумерованый список", "list_number", id="number-list"),
)

EMPTY_BLOCK_TYPES = (
    pytest.param("Заголовок", "title", "QA editor title", id="title"),
    pytest.param("Основной текст", "main", "QA editor main", id="main"),
    pytest.param(
        "Маркированый список",
        "list_bullet",
        "QA editor bullet",
        id="bullet-list",
    ),
    pytest.param(
        "Нумерованый список",
        "list_number",
        "QA editor number",
        id="number-list",
    ),
)

SAVED_CLICK_BLOCK_TYPES = (
    pytest.param("Заголовок", "title", "QA editor title", id="title"),
    pytest.param("Основной текст", "main", "QA editor main", id="main"),
    pytest.param("Маркированый список", "list_bullet", "QA editor bullet", id="bullet-list"),
    pytest.param("Нумерованый список", "list_number", "QA editor number", id="number-list"),
)

PARAGRAPH_AND_HEADING_TAB_TYPES = (
    pytest.param("Основной текст", "main", "QA editor main", id="main"),
)

LINK_POPOVER_BLOCK_TYPES = (
    pytest.param("Основной текст", "main", "QA editor main", id="main"),
)

LEGACY_TEMPLATE_HTML_CASES = (
    pytest.param("Trailing text<br>", "main", "Trailing text", id="trailing-br"),
    pytest.param("First<br>Second", "main", "FirstSecond", id="internal-br"),
    pytest.param("<div>Wrapped text</div>", "main", "Wrapped text", id="div-wrapper"),
    pytest.param("Prefix<div>Inner text</div>", "main", "PrefixInner text", id="prefix-div"),
    pytest.param("<div></div><div>Visible</div><br>", "main", "Visible", id="empty-div-br"),
    pytest.param(
        "<b>Bold</b><i>Italic</i><u>Underlined</u>",
        "main",
        "BoldItalicUnderlined",
        id="inline-marks",
    ),
    pytest.param(
        "<div>Top</div><div>Bottom</div>",
        "title",
        "TopBottom",
        id="nested-title-div",
    ),
    pytest.param(
        "Alpha&nbsp;Beta",
        "main",
        "Alpha&nbsp;Beta",
        id="literal-nbsp-text",
    ),
)

TRAILING_NEWLINE_CASES = (
    pytest.param("Alpha\n\nBeta\n", "Alpha\n\nBeta", "main", "p", 3, id="main-lf"),
    pytest.param("Alpha\nBeta\n", "Alpha\nBeta", "title", "br", 1, id="title-lf"),
    pytest.param("First\nSecond\r\n", "First\nSecond", "list_bullet", "li", 2, id="bullet-crlf"),
    pytest.param(["First\n", "Second\r\n"], ["First", "Second"], "list_number", "li", 2, id="number-array"),
)

COMPLEX_LEGACY_PRESENTATIONS = (
    pytest.param(14083, {"text": 30, "msoGroup": 20, "chart": 1}, id="smart-objects"),
)

RICH_CLIPBOARD_SANITIZATION_CASES = (
    pytest.param(
        '<html><body><!--StartFragment--><p class="MsoNormal">Alpha&nbsp;Beta</p>'
        '<p style="margin:0"><span style="font-weight:700">Gamma</span></p>'
        '<!--EndFragment--></body></html>',
        "Alpha Beta\nGamma",
        ("Alpha", "Beta", "Gamma"),
        ("&nbsp;", "MsoNormal", "StartFragment"),
        id="word-nbsp-and-mso-markup",
    ),
    pytest.param(
        '<div>First&nbsp;<strong>line</strong><br><span style="color:red">Second line</span></div>',
        "First line\nSecond line",
        ("First", "line", "Second"),
        ("&nbsp;", "<strong", "<span"),
        id="html-inline-formatting",
    ),
    pytest.param(
        '<p>Safe text<img src="x" onerror="window.__sliderQaXss=1">'
        '<script>window.__sliderQaXss=2</script></p>',
        "Safe text",
        ("Safe", "text"),
        ("onerror", "<script", "__sliderQaXss"),
        id="active-content",
    ),
)


def _presentation_fingerprint(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _item_type_counts(payload: dict) -> dict[str, int]:
    counts: dict[str, int] = {}
    for slide in payload.get("slides", []):
        for item in slide.get("items", []):
            item_type = str(item.get("type"))
            counts[item_type] = counts.get(item_type, 0) + 1
    return counts


def _item_geometry(payload: dict) -> list[dict]:
    keys = ("id", "type", "left", "top", "width", "height", "angle", "zIndex")
    return [
        {key: item.get(key) for key in keys}
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
    ]


def _assert_item_geometry_stable(before: list[dict], after: list[dict]) -> None:
    assert len(after) == len(before)
    for expected, actual in zip(before, after, strict=True):
        for key in ("id", "type", "left", "top", "width", "angle", "zIndex"):
            assert actual[key] == expected[key], (
                f"Геометрия item {expected['id']} изменила {key}: "
                f"{expected[key]!r} -> {actual[key]!r}"
            )
        if expected["type"] == "text":
            assert abs(float(actual["height"]) - float(expected["height"])) <= 2.0
        else:
            assert actual["height"] == expected["height"]


@pytest.fixture(scope="function")
def editor_text_blocks_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(
        api_client,
        auth_token,
        presentation_id,
        owner=TEXT_BLOCKS_PROFILE["cleanup"]["owner"],
        timeout_seconds=TEXT_BLOCKS_PROFILE["time_budgets"]["cleanup_seconds"],
    )


@pytest.fixture(scope="function")
def editor_empty_template_text_presentation(api_client, auth_token) -> int:
    source_id = 3086
    source_payload = copy.deepcopy(get_presentation_json(api_client, auth_token, source_id))
    stack = [source_payload]
    prepared_id = None
    while stack and prepared_id is None:
        value = stack.pop()
        if isinstance(value, dict):
            if value.get("type") == "text" and value.get("oldId") and value.get("placeholder"):
                value["value"] = {"type": "doc", "content": [{"type": "paragraph"}]}
                prepared_id = str(value["id"])
                break
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    assert prepared_id, "Template 3086 не содержит text с oldId и placeholder"

    presentation_id = create_disposable_presentation(api_client, auth_token)
    set_presentation_json(api_client, auth_token, presentation_id, source_payload)
    allure.attach(
        f"source={source_id}; prepared_text_id={prepared_id}",
        name="Источник template fixture",
        attachment_type=allure.attachment_type.TEXT,
    )
    yield presentation_id
    delete_presentation(
        api_client,
        auth_token,
        presentation_id,
        owner=TEXT_BLOCKS_PROFILE["cleanup"]["owner"],
        timeout_seconds=TEXT_BLOCKS_PROFILE["time_budgets"]["cleanup_seconds"],
    )


def _open_text_blocks_editor(page: Page, ui_base_url: str, presentation_id: int):
    failures, console = open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")
    _wait_for_text_blocks_editor_ready(page)
    return failures, console


def _click_text_option(page: Page, expected_type: str) -> None:
    menu_item = page.get_by_role("menuitem", name=f"Text add: {expected_type}")
    expect(menu_item).to_be_visible(timeout=10_000)
    menu_item.click()


def _text_aria_snapshot(page: Page) -> dict:
    return page.evaluate("""() => window.__SLIDER_QA__.getTextAriaSnapshot()""")


def _wait_for_snapshot_item_state(
    page: Page,
    text_id: str,
    *,
    expected_type: str | None = None,
    selected: bool | None = None,
    editing: bool | None = None,
) -> dict:
    try:
        page.wait_for_function(
            """([textId, expectedType, selected, editing]) => {
                const item = window.__SLIDER_QA__?.getTextAriaSnapshot?.()
                    ?.items.find((entry) => String(entry.id) === String(textId));
                if (!item) return false;
                if (expectedType !== null && item.textType !== expectedType) return false;
                if (selected !== null && item.selected !== selected) return false;
                if (editing !== null && item.editing !== editing) return false;
                return true;
            }""",
            arg=[text_id, expected_type, selected, editing],
            timeout=10_000,
        )
    except PlaywrightTimeoutError as exc:
        state = page.evaluate(
            """([textId, expectedType, selected, editing]) => {
                const active = document.activeElement?.closest?.('[data-text-id]');
                const selection = window.getSelection();
                const node = selection?.anchorNode;
                const element = node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement;
                return {
                    expected: { textId, expectedType, selected, editing },
                    snapshot: window.__SLIDER_QA__?.getTextAriaSnapshot?.(),
                    activeTextId: active?.getAttribute('data-text-id') || null,
                    selectionTextId: element?.closest?.('[data-text-id]')?.getAttribute('data-text-id') || null,
                };
            }""",
            [text_id, expected_type, selected, editing],
        )
        raise AssertionError(f"Text aria snapshot не перешел в ожидаемое состояние: {state}") from exc
    return _snapshot_item(page, text_id)


def _snapshot_item(page: Page, text_id: str) -> dict:
    page.wait_for_function(
        """(textId) => window.__SLIDER_QA__?.getTextAriaSnapshot?.()
            ?.items.some((item) => String(item.id) === String(textId))""",
        arg=text_id,
        timeout=10_000,
    )
    snapshot = _text_aria_snapshot(page)
    for item in snapshot["items"]:
        if str(item["id"]) == str(text_id):
            return item
    raise AssertionError(f"Text aria snapshot не содержит item {text_id}: {snapshot}")


def _toolbar_button(item: dict, name: str) -> dict:
    toolbar = item.get("toolbar")
    assert toolbar, f"Text item {item.get('id')} не содержит toolbar snapshot"
    for button in toolbar["buttons"]:
        if button["name"] == name:
            return button
    raise AssertionError(f"Toolbar button {name!r} не найден: {toolbar['buttons']}")


def _assert_created_text_snapshot(page: Page, text_id: str, expected_type: str) -> dict:
    item = _wait_for_snapshot_item_state(
        page,
        text_id,
        expected_type=expected_type,
        selected=True,
        editing=True,
    )
    assert item["textType"] == expected_type
    if item.get("role") is not None:
        assert item["role"] == "group"
    assert item["editor"]["role"] == "textbox"
    assert item["editor"]["ariaPlaceholder"] == "Введите текст"
    assert item["toolbar"]["role"] == "toolbar"
    assert item["toolbar"]["ariaLabel"] == "Text toolbar"
    return item


def _create_text_block(page: Page, _label: str, expected_type: str) -> str:
    before_ids = [str(item["id"]) for item in _text_aria_snapshot(page)["items"]]
    click_content_tool(page, "text")
    _click_text_option(page, expected_type)
    page.wait_for_function(
        """([expectedType, beforeIds]) => {
            const before = new Set(beforeIds);
            return Boolean(window.__SLIDER_QA__?.getTextAriaSnapshot?.()
                ?.items.some((item) =>
                    item.textType === expectedType
                    && !before.has(String(item.id))
                    && item.selected === true
                    && item.editing === true
                    && item.editor?.role === 'textbox'
                ));
        }""",
        arg=[expected_type, before_ids],
        timeout=10_000,
    )

    text_id = page.evaluate(
        """([expectedType, beforeIds]) => {
            const before = new Set(beforeIds);
            const item = window.__SLIDER_QA__?.getTextAriaSnapshot?.()
                ?.items.find((entry) =>
                    entry.textType === expectedType
                    && !before.has(String(entry.id))
                    && entry.selected === true
                    && entry.editing === true
                    && entry.editor?.role === 'textbox'
                );
            return item ? String(item.id) : '';
        }""",
        [expected_type, before_ids],
    )
    assert text_id, f"Не найден созданный текстовый блок типа {expected_type}"
    _assert_created_text_snapshot(page, text_id, expected_type)
    editor = _text_editor(page, text_id)
    expect(editor).to_be_visible(timeout=10_000)
    _wait_for_editor_focus(page, text_id)
    return text_id


def _text_object(page: Page, text_id: str):
    return page.locator(f'#editorLayer #item_parent[data-id="{text_id}"][data-type="text"]').first


def _text_editor(page: Page, text_id: str):
    return page.locator(f'#editorLayer [role="textbox"][data-text-id="{text_id}"]').first


def _template_text_border_state(page: Page, text_id: str) -> dict:
    expect(
        _text_object(page, text_id).locator('[data-text-type][data-lorem-mode]')
    ).to_have_css("border-top-style", "dashed", timeout=10_000)
    return page.evaluate(
        """(textId) => {
            const editor = document.querySelector(
                `#editorLayer [role="textbox"][data-text-id="${textId}"]`,
            );
            const item = editor?.closest('#item_parent');
            if (!editor) {
                return { found: false, style: null, width: null, color: null };
            }

            const isDashed = (style) => {
                return (style.borderStyle && style.borderStyle.includes('dashed')) ||
                    (style.borderTopStyle && style.borderTopStyle.includes('dashed')) ||
                    (style.borderRightStyle && style.borderRightStyle.includes('dashed')) ||
                    (style.borderBottomStyle && style.borderBottomStyle.includes('dashed')) ||
                    (style.borderLeftStyle && style.borderLeftStyle.includes('dashed'));
            };

            let node = editor;
            while (node) {
                const style = getComputedStyle(node);
                if (isDashed(style)) {
                    return {
                        found: true,
                        style: style.borderStyle,
                        width: style.borderWidth,
                        color: style.borderColor,
                    };
                }
                if (node === item) {
                    break;
                }
                node = node.parentElement;
            }
            return { found: false, style: null, width: null, color: null,
                nodes: Array.from((item || editor).querySelectorAll('*')).map(e => ({
                    tag: e.tagName, cls: e.className,
                    border: getComputedStyle(e).borderStyle,
                    outline: getComputedStyle(e).outlineStyle,
                })) };
        }""",
        text_id,
    )


def _current_board(page: Page):
    return page.locator('#editorLayer #board[data-cur-board="current"]').first


def _active_editor_id(page: Page) -> str | None:
    return page.evaluate(
        """() => {
            const active = document.activeElement?.closest?.('[data-text-id]');
            if (active) return active.getAttribute('data-text-id');
            const selection = window.getSelection();
            const node = selection?.anchorNode;
            const element = node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement;
            return element?.closest?.('[data-text-id]')?.getAttribute('data-text-id') || null;
        }"""
    )


_IS_EDITOR_ACTIVE_JS = """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            if (!host) return false;
            if (document.activeElement && host.contains(document.activeElement)) return true;
            const selection = window.getSelection();
            return Boolean(selection?.anchorNode && host.contains(selection.anchorNode));
        }"""


def _is_editor_active(page: Page, text_id: str) -> bool:
    return page.evaluate(_IS_EDITOR_ACTIVE_JS, text_id)


def _wait_for_editor_focus(page: Page, text_id: str) -> None:
    page.wait_for_function(_IS_EDITOR_ACTIVE_JS, arg=text_id, timeout=10_000)


_WAIT_FOR_EDITOR_BLUR_JS = """(textId) => {
            const snapshotItem = window.__SLIDER_QA__?.getTextAriaSnapshot?.()
                ?.items.find((item) => String(item.id) === String(textId));
            if (snapshotItem && snapshotItem.editing === false) return true;

            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            if (!host) return true;
            if (document.activeElement && host.contains(document.activeElement)) return false;
            const selection = window.getSelection();
            return !selection?.anchorNode || !host.contains(selection.anchorNode);
        }"""


def _wait_for_editor_blur(page: Page, text_id: str) -> None:
    page.wait_for_function(_WAIT_FOR_EDITOR_BLUR_JS, arg=text_id, timeout=10_000)


def _focus_text_editor_for_typing(page: Page, text_id: str) -> None:
    item = _snapshot_item(page, text_id)
    editor = _text_editor(page, text_id)
    expect(editor).to_be_visible(timeout=10_000)
    if item.get("editing") is not True or not _is_editor_active(page, text_id):
        hover_shield = page.locator(f'[data-yandex-hover-shield="{text_id}"]:visible')
        if hover_shield.count():
            hover_shield.click()
            item = _wait_for_snapshot_item_state(page, text_id, selected=True)
        if item.get("editing") is not True:
            editor.click()
    content = editor.locator('[contenteditable="true"]').first
    expect(content).to_be_visible(timeout=10_000)
    content.click()
    _wait_for_editor_focus(page, text_id)


_WAIT_FOR_LIST_ITEMS_COUNT_JS = """([textId, expectedCount]) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            return Boolean(host && host.querySelectorAll('li[aria-level]').length >= expectedCount);
        }"""


def _wait_for_list_items_count(page: Page, text_id: str, expected_count: int) -> None:
    page.wait_for_function(_WAIT_FOR_LIST_ITEMS_COUNT_JS, arg=[text_id, expected_count], timeout=10_000)


def _create_two_item_list(page: Page, label: str, expected_type: str) -> str:
    """Создать список из двух пунктов: корневой вводится, второй появляется после Enter."""
    text_id = _create_text_block(page, label, expected_type)
    page.keyboard.type("Root item")
    page.keyboard.press("Enter")
    _wait_for_list_items_count(page, text_id, 2)
    return text_id


_WAIT_FOR_TABULATION_COUNT_JS = """([textId, expectedCount]) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            return Boolean(host && host.querySelectorAll('span[data-type="tabulation"]').length === expectedCount);
        }"""


def _wait_for_tabulation_count(page: Page, text_id: str, expected_count: int) -> None:
    page.wait_for_function(_WAIT_FOR_TABULATION_COUNT_JS, arg=[text_id, expected_count], timeout=10_000)
    widths = page.evaluate(
        """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            return Array.from(host?.querySelectorAll('span[data-type="tabulation"]') ?? [])
                .map(tab => tab.style.width);
        }""",
        text_id,
    )
    assert widths == ["2em"] * expected_count, (
        f"Tabulation должна иметь семантическую ширину 2em: {widths}"
    )


def _list_indent_values(page: Page, text_id: str) -> list[int]:
    return page.evaluate(
        """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            if (!host) return [];
            return Array.from(host.querySelectorAll('li[aria-level]'))
                .map((li) => Number(li.getAttribute('aria-level')) - 1);
        }""",
        text_id,
    )


def _list_style_types(page: Page, text_id: str) -> list[str]:
    return _text_editor(page, text_id).locator("ul, ol").evaluate_all(
        "nodes => nodes.map(node => getComputedStyle(node).listStyleType)"
    )


_FIRST_LIST_MARKER_STYLE_JS = """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            const li = host?.querySelector('li[aria-level]');
            const text = li?.querySelector('p, h1') || li;
            if (!li || !text) return null;
            const marker = getComputedStyle(li, '::marker');
            const content = getComputedStyle(text);
            return {
                markerFontSize: marker.fontSize,
                textFontSize: content.fontSize,
                markerColor: marker.color,
                textColor: content.color,
            };
        }"""


def _first_list_marker_style(page: Page, text_id: str) -> dict:
    return page.evaluate(_FIRST_LIST_MARKER_STYLE_JS, text_id)


_FIRST_LIST_MARKER_AND_LEAF_COLOR_JS = """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            const item = host?.querySelector('li[aria-level]');
            const walker = document.createTreeWalker(item, NodeFilter.SHOW_TEXT);
            let firstLeaf = null;
            while (walker.nextNode()) {
                if (walker.currentNode.textContent) {
                    firstLeaf = walker.currentNode.parentElement;
                    break;
                }
            }
            return {
                marker: item ? getComputedStyle(item, '::marker').color : null,
                firstLeaf: firstLeaf ? getComputedStyle(firstLeaf).color : null,
            };
        }"""


def _first_list_marker_and_leaf_color(page: Page, text_id: str) -> dict:
    return page.evaluate(_FIRST_LIST_MARKER_AND_LEAF_COLOR_JS, text_id)


def _wait_for_list_indent_values(page: Page, text_id: str, expected_values: list[int]) -> None:
    try:
        page.wait_for_function(
            """([textId, expectedValues]) => {
                const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
                if (!host) return false;
                const values = Array.from(host.querySelectorAll('li[aria-level]'))
                    .map((li) => Number(li.getAttribute('aria-level')) - 1);
                return JSON.stringify(values) === JSON.stringify(expectedValues);
            }""",
            arg=[text_id, expected_values],
            timeout=10_000,
        )
    except PlaywrightTimeoutError as exc:
        state = page.evaluate(
            """([textId, expectedValues]) => {
                const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
                const selection = window.getSelection();
                const node = selection?.anchorNode;
                return {
                    expectedValues,
                    actualValues: host ? Array.from(host.querySelectorAll('li[aria-level]'))
                        .map((li) => Number(li.getAttribute('aria-level')) - 1) : [],
                    text: host?.textContent || null,
                    selection: {
                        anchorText: node?.textContent || null,
                        anchorOffset: selection?.anchorOffset ?? null,
                        focusOffset: selection?.focusOffset ?? null,
                    },
                };
            }""",
            [text_id, expected_values],
        )
        raise AssertionError(f"Уровни списка не достигли ожидаемого состояния: {state}") from exc


def _wait_for_text_object(page: Page, text_id: str) -> None:
    try:
        expect(_text_object(page, text_id)).to_be_visible(timeout=10_000)
    except AssertionError as exc:
        state = page.evaluate(
            """(textId) => ({
                snapshot: window.__SLIDER_QA__?.getTextAriaSnapshot?.(),
                itemParents: Array.from(document.querySelectorAll('#editorLayer #item_parent')).map((el) => ({
                    dataId: el.getAttribute('data-id'),
                    dataType: el.getAttribute('data-type'),
                    text: el.textContent?.slice(0, 120) || '',
                })),
                textIdExists: Boolean(document.querySelector(`#editorLayer [data-text-id="${textId}"]`)),
            })""",
            text_id,
        )
        raise AssertionError(f"Сохраненный текстовый блок {text_id} отсутствует после blur: {state}") from exc


def _wait_for_text_object_contains(page: Page, text_id: str, value: str) -> None:
    editor = _text_editor(page, text_id)
    text_object = _text_object(page, text_id)
    try:
        if editor.count():
            expect(editor).to_contain_text(value, timeout=10_000)
        else:
            expect(text_object).to_contain_text(value, timeout=10_000)
        return
    except AssertionError as exc:
        state = page.evaluate(
            """([textId, expected]) => {
                const parent = document.querySelector(`#editorLayer #item_parent[data-id="${textId}"][data-type="text"]`);
                const editor = document.querySelector(`#editorLayer [role="textbox"][data-text-id="${textId}"]`);
                const content = editor?.querySelector('[contenteditable="true"]');
                return {
                    expected,
                    snapshot: window.__SLIDER_QA__?.getTextAriaSnapshot?.(),
                    activeEditorId: document.activeElement?.closest?.('[data-text-id]')?.getAttribute('data-text-id') || null,
                    parentText: parent?.textContent || null,
                    editorText: editor?.textContent || null,
                    contentText: content?.textContent || null,
                    contentHtml: content?.innerHTML?.slice(0, 500) || null,
                };
            }""",
            [text_id, value],
        )
        raise AssertionError(f"Текстовый блок не содержит ожидаемое значение: {state}") from exc


_WAIT_FOR_TEXT_OBJECT_NOT_CONTAINS_JS = """([textId, value]) => {
            const parent = document.querySelector(`#editorLayer #item_parent[data-id="${textId}"][data-type="text"]`);
            const editor = document.querySelector(`#editorLayer [role="textbox"][data-text-id="${textId}"]`);
            const hosts = [parent, editor].filter(Boolean);
            return hosts.length > 0 && hosts.every((host) => !host.textContent?.includes(value));
        }"""


def _wait_for_text_object_not_contains(page: Page, text_id: str, value: str) -> None:
    page.wait_for_function(_WAIT_FOR_TEXT_OBJECT_NOT_CONTAINS_JS, arg=[text_id, value], timeout=10_000)


_WAIT_FOR_TEXT_LINK_HREF_JS = """([textId, hrefPart]) => {
            const host = document.querySelector(`#editorLayer #item_parent[data-id="${textId}"][data-type="text"]`)
                || document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            if (!host) return false;
            return Array.from(host.querySelectorAll('a[href]'))
                .some((link) => link.getAttribute('href')?.includes(hrefPart));
        }"""


def _wait_for_text_link_href(page: Page, text_id: str, href_part: str) -> None:
    page.wait_for_function(_WAIT_FOR_TEXT_LINK_HREF_JS, arg=[text_id, href_part], timeout=10_000)


def _wait_for_text_blocks_editor_ready(page: Page) -> None:
    expect(page.locator("#editorLayer")).to_be_visible(timeout=10_000)
    page.wait_for_function("() => Boolean(window.__SLIDER_QA__?.getTextAriaSnapshot)", timeout=10_000)
    expect(page.locator('[data-modal-type="text"]')).to_have_count(1, timeout=10_000)


def _click_toolbar_button(page: Page, name: str) -> None:
    toolbar = page.get_by_role("toolbar", name="Text toolbar").first
    expect(toolbar).to_be_visible(timeout=10_000)
    button = toolbar.get_by_role("menuitem", name=name)
    expect(button).to_be_visible(timeout=10_000)
    button.click(timeout=10_000)


def _open_selected_item_side_menu(page: Page) -> None:
    """Open the selected item's side menu through the production ellipsis control."""
    toolbar = page.get_by_role("toolbar", name="Text toolbar").first
    expect(toolbar).to_be_visible(timeout=10_000)
    trigger = toolbar.locator('[class*="right_button"]')
    expect(trigger).to_have_count(1)
    trigger.click(trial=True)
    trigger.click()
    expect(page.locator('input[class*="color_option_hex"]:visible').first).to_be_visible(timeout=10_000)


def _visible_number_input_by_range(page: Page, *, minimum: str, maximum: str, step: str):
    """Resolve one side-menu numeric control by its public HTML range contract."""
    locator = page.locator(
        f'input[type="number"][min="{minimum}"][max="{maximum}"][step="{step}"]:visible'
    )
    if locator.count() != 1:
        visible_inputs = page.locator("input:visible").evaluate_all(
            """inputs => inputs.map(input => ({
                type: input.type,
                value: input.value,
                min: input.min,
                max: input.max,
                step: input.step,
                ariaLabel: input.getAttribute('aria-label'),
                placeholder: input.getAttribute('placeholder'),
                parentText: input.parentElement?.parentElement?.innerText?.slice(0, 120),
            }))"""
        )
        raise AssertionError(
            f"Не найден уникальный numeric input {minimum}..{maximum}/{step}: {visible_inputs}"
        )
    return locator


def _click_board_outside_items(page: Page, *, button: str = "left") -> None:
    board = _current_board(page)
    expect(board).to_be_visible(timeout=10_000)
    point = page.evaluate(
        """() => {
            const board = document.querySelector('#editorLayer #board[data-cur-board="current"]');
            if (!board) return null;
            const boardRect = board.getBoundingClientRect();
            const itemRects = Array.from(document.querySelectorAll('#editorLayer #item_parent'))
                .map((item) => item.getBoundingClientRect());
            const candidates = [
                [boardRect.left + 24, boardRect.top + 24],
                [boardRect.right - 24, boardRect.top + 24],
                [boardRect.left + 24, boardRect.bottom - 24],
                [boardRect.right - 24, boardRect.bottom - 24],
                [boardRect.left + boardRect.width / 2, boardRect.top + 24],
                [boardRect.left + boardRect.width / 2, boardRect.bottom - 24],
            ];
            const isOutsideItems = ([x, y]) => itemRects.every((rect) =>
                x < rect.left - 12
                || x > rect.right + 12
                || y < rect.top - 12
                || y > rect.bottom + 12
            );
            const point = candidates.find(isOutsideItems);
            return point ? { x: point[0], y: point[1] } : null;
        }"""
    )
    assert point, "Не удалось найти пустую точку слайда вне текстовых/графических объектов"
    page.mouse.click(point["x"], point["y"], button=button)


def _click_near_text_block_outside_selection(page: Page, text_id: str) -> None:
    point = page.evaluate(
        """(textId) => {
            const board = document.querySelector('#editorLayer #board[data-cur-board="current"]');
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            const boardRect = board?.getBoundingClientRect() ?? null;
            const hostRect = host?.getBoundingClientRect() ?? null;
            const insideViewport = ([x, y]) =>
                x > 8 && x < window.innerWidth - 8 && y > 8 && y < window.innerHeight - 8;
            const outsideHost = ([x, y]) => !hostRect
                || x < hostRect.left - 12
                || x > hostRect.right + 12
                || y < hostRect.top - 12
                || y > hostRect.bottom + 12;
            const isSafeTarget = ([x, y]) => {
                const target = document.elementFromPoint(x, y);
                return Boolean(
                    target
                    && !target.closest(
                        '[data-text-id], #editContent, button, a, input, textarea, select, [role="button"], [role="menuitem"]'
                    )
                );
            };
            const boardCandidates = boardRect ? [
                [boardRect.left + 12, boardRect.top + 12],
                [boardRect.right - 12, boardRect.top + 12],
                [boardRect.left + 12, boardRect.bottom - 12],
                [boardRect.right - 12, boardRect.bottom - 12],
                [boardRect.left + boardRect.width / 2, boardRect.bottom - 12],
            ] : [];
            const viewportCandidates = [
                [16, 16],
                [window.innerWidth - 16, 16],
                [16, window.innerHeight - 16],
                [window.innerWidth - 16, window.innerHeight - 16],
                [window.innerWidth / 2, window.innerHeight - 16],
            ];
            const result = [...boardCandidates, ...viewportCandidates].find((candidate) =>
                insideViewport(candidate) && outsideHost(candidate) && isSafeTarget(candidate)
            );
            return result ? { x: result[0], y: result[1] } : null;
        }""",
        text_id,
    )
    assert point, f"Не удалось найти точку рядом с текстовым блоком {text_id} вне его выделения"
    page.mouse.click(point["x"], point["y"])


def _click_locator_center(page: Page, selector) -> None:
    selector.scroll_into_view_if_needed(timeout=10_000)
    box = selector.bounding_box()
    assert box, "Не удалось определить координаты элемента"
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def _click_locator_near_top_left(page: Page, selector) -> None:
    selector.scroll_into_view_if_needed(timeout=10_000)
    box = selector.bounding_box()
    assert box, "Не удалось определить координаты элемента"
    page.mouse.click(box["x"] + min(8, max(1, box["width"] / 4)), box["y"] + min(8, max(1, box["height"] / 4)))


def _select_text_frame(page: Page, text_id: str) -> None:
    """Select a text item while leaving its rich-text editor inactive."""
    _text_object(page, text_id).click(position={"x": 2, "y": 2})
    layer_menu = page.get_by_role("menuitem", name="Layer menu", exact=True)
    expect(layer_menu).to_be_visible(timeout=10_000)
    layer_menu.click()
    page.get_by_role("option", name="Показать слои", exact=True).click()
    layers = page.locator('[class*="layersMenuWorkingArea"]:visible')
    expect(layers).to_be_visible(timeout=10_000)
    text_rows = layers.locator('span[title^="Текст "]')
    expect(text_rows).to_have_count(1)
    text_rows.locator("..").click()
    _wait_for_snapshot_item_state(page, text_id, selected=True, editing=False)


def _selected_text_move_border(page: Page):
    """Return the interactive selection stroke used by useTextBorderDrag."""
    svgs = page.locator("#editorLayer svg")
    matching_indexes = svgs.evaluate_all(
        """nodes => nodes.map((node, index) => ({
            index,
            matches: Array.from(node.querySelectorAll('path'))
                .some(path => getComputedStyle(path).cursor === 'move')
        })).filter(item => item.matches).map(item => item.index)"""
    )
    if not matching_indexes:
        debug = page.locator("#editorLayer svg path").evaluate_all(
            """paths => paths.map(path => ({
                style: path.getAttribute('style'),
                cursor: getComputedStyle(path).cursor,
                pointerEvents: getComputedStyle(path).pointerEvents,
                d: path.getAttribute('d'),
            })).filter(item => item.cursor !== 'auto' || item.pointerEvents !== 'none')"""
        )
        raise AssertionError(f"Selection-border с cursor=move не найден: {debug}")
    return svgs.nth(matching_indexes[0])


def _type_and_save_text(page: Page, text_id: str, value: str) -> None:
    _wait_for_editor_focus(page, text_id)
    page.keyboard.insert_text(value)
    _wait_for_text_object_contains(page, text_id, value)
    page.wait_for_timeout(600)
    _click_near_text_block_outside_selection(page, text_id)
    _wait_for_editor_blur(page, text_id)
    _wait_for_text_object_contains(page, text_id, value)


def _open_text_ai_language_picker(page: Page) -> tuple[object, object, object]:
    """Open the selected-text translation UI through its public ARIA contract."""
    _click_toolbar_button(page, "Toggle text ai")
    ai_menu = page.get_by_role("option", name="Translate text", exact=True)
    expect(ai_menu).to_be_visible(timeout=10_000)
    ai_menu.click()

    search = page.get_by_placeholder("Начните вводить", exact=True)
    expect(search).to_be_visible(timeout=10_000)
    language = page.get_by_role("option", name="Translate text to Английский", exact=True)
    expect(language).to_be_visible(timeout=10_000)
    return ai_menu, search, language


def _text_ai_language_picker_geometry(page: Page) -> dict:
    return page.evaluate(
        """() => {
            const search = document.querySelector('input[placeholder="Начните вводить"]');
            const panel = search?.closest('[class*="modal_content"]');
            const overlay = panel?.parentElement;
            const languageButton = panel?.querySelector('[aria-label="Translate text to Английский"]');
            const aiButton = document.querySelector('[aria-label="Toggle text ai"]');
            const rect = element => element ? element.getBoundingClientRect() : null;
            const style = element => element ? getComputedStyle(element) : null;
            return {
                viewport: { width: window.innerWidth, height: window.innerHeight },
                panelRect: rect(panel),
                overlayRect: rect(overlay),
                aiButtonRect: rect(aiButton),
                languageButtonRect: rect(languageButton),
                panelPosition: style(panel)?.position || null,
                overlayPosition: style(overlay)?.position || null,
                activeBackground: style(aiButton)?.backgroundColor || null,
                quickMenuVisible: Boolean(document.querySelector('[aria-label="Translate text"]')),
                visibleLanguageButtons: panel
                    ? Array.from(panel.querySelectorAll('[aria-label^="Translate text to "]'))
                        .filter(element => {
                            const bounds = element.getBoundingClientRect();
                            const panelBounds = panel.getBoundingClientRect();
                            return bounds.bottom > panelBounds.top && bounds.top < panelBounds.bottom;
                        }).length
                    : 0,
            };
        }"""
    )


def _replace_and_save_text(page: Page, text_id: str, value: str) -> None:
    """Replace a saved block value and reproduce the manual blur transition."""
    _focus_text_editor_for_typing(page, text_id)
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.type(value)
    _wait_for_text_object_contains(page, text_id, value)
    page.wait_for_timeout(600)
    _click_near_text_block_outside_selection(page, text_id)
    _wait_for_editor_blur(page, text_id)
    _wait_for_text_object_contains(page, text_id, value)


def _tree_contains_text(value, expected: str) -> bool:
    if isinstance(value, str):
        return expected in value
    if isinstance(value, dict):
        return any(_tree_contains_text(child, expected) for child in value.values())
    if isinstance(value, list):
        return any(_tree_contains_text(child, expected) for child in value)
    return False


def _first_document_node(value, node_type: str) -> dict:
    """Return the first ProseMirror node with the requested type."""
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            if current.get("type") == node_type:
                return current
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))
    raise AssertionError(f"ProseMirror node {node_type!r} не найден: {value!r}")


def _persisted_text_item(payload: dict, text_id: str) -> dict:
    """Find one text item by stable ID in the persisted presentation tree."""
    stack = [payload]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            if value.get("type") == "text" and str(value.get("id")) == str(text_id):
                return value
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    raise AssertionError(f"Persisted presentation не содержит text item {text_id}")


def _contains_text_item_id(payload: dict, text_id: str) -> bool:
    stack = [payload]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            if value.get("type") == "text" and str(value.get("id")) == str(text_id):
                return True
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return False


def _persisted_text_items(payload: dict) -> list[dict]:
    """Collect persisted text items without relying on slide-array layout details."""
    result: list[dict] = []
    stack = [payload]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            if value.get("type") == "text" and value.get("id") is not None:
                result.append(value)
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return result


def _document_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        own = value.get("text") if isinstance(value.get("text"), str) else ""
        return own + _document_text(value.get("content", []))
    if isinstance(value, list):
        return "".join(_document_text(child) for child in value)
    return ""


def _text_leaf_marks(value, expected_text: str) -> set[str]:
    """Return mark types for the exact ProseMirror text leaf."""
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            if current.get("type") == "text" and current.get("text") == expected_text:
                return {
                    str(mark.get("type"))
                    for mark in current.get("marks", [])
                    if isinstance(mark, dict) and mark.get("type")
                }
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))
    raise AssertionError(f"Text leaf {expected_text!r} не найден: {value!r}")


def _text_leaf_mark_attrs(value, expected_text: str, mark_type: str) -> dict:
    """Return attributes of one mark on the exact ProseMirror text leaf."""
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            if current.get("type") == "text" and current.get("text") == expected_text:
                mark = next(
                    (
                        item
                        for item in current.get("marks", [])
                        if isinstance(item, dict) and item.get("type") == mark_type
                    ),
                    None,
                )
                return {} if mark is None else dict(mark.get("attrs") or {})
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))
    raise AssertionError(f"Text leaf {expected_text!r} не найден: {value!r}")


def _collect_text_leaves_with_marks(value) -> list[tuple[str, set[str], dict]]:
    """Collect text leaves in document order with mark set and raw attributes."""

    def visit(node, out):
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
                out.append((str(node.get("text", "")), marks, attrs))
                return

            content = node.get("content")
            if isinstance(content, list):
                for child in content:
                    visit(child, out)
            return
        if isinstance(node, list):
            for item in node:
                visit(item, out)

    result: list[tuple[str, set[str], dict]] = []
    visit(value, result)
    return result


def _text_range_mark_info(value) -> list[tuple[set[str], dict]]:
    """Expand persisted leaves to character positions for split-range assertions."""
    result: list[tuple[set[str], dict]] = []
    for text, marks, attrs in _collect_text_leaves_with_marks(value):
        result.extend((marks, attrs) for _ in text)
    return result


def _document_text_style_sizes(value) -> list[tuple[str, str | None]]:
    """Collect visible text leaves and their persisted textStyle font sizes."""
    result: list[tuple[str, str | None]] = []
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            if current.get("type") == "text" and isinstance(current.get("text"), str):
                text_style = next(
                    (
                        mark
                        for mark in current.get("marks", [])
                        if isinstance(mark, dict) and mark.get("type") == "textStyle"
                    ),
                    None,
                )
                size = None if text_style is None else text_style.get("attrs", {}).get("fontSize")
                result.append((current["text"], size))
            else:
                stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))
    return result


def _matches_theme_color(value: object, color_key: str, resolved_hex: str) -> bool:
    normalized = str(value or "").strip().lower()
    return normalized in {
        color_key.lower(),
        resolved_hex.lower(),
        f"var(--color-{color_key.lower()})",
    }


def _select_text_range(page: Page, text_id: str, *, start: int, length: int) -> None:
    _focus_text_editor_for_typing(page, text_id)
    page.keyboard.press("Home")
    for _ in range(start):
        page.keyboard.press("ArrowRight")
    for _ in range(length):
        page.keyboard.press("Shift+ArrowRight")
    page.wait_for_function(
        "expectedLength => window.getSelection()?.toString().length === expectedLength",
        arg=length,
        timeout=10_000,
    )


def _place_caret_at_text_start(page: Page, text_id: str, text: str) -> None:
    """Set only the caret precondition; the tested keyboard command remains real."""
    placed = page.evaluate(
        """([textId, expectedText]) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            if (!host) return false;
            const walker = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
                const node = walker.currentNode;
                if (node.textContent === expectedText) {
                    const range = document.createRange();
                    range.setStart(node, 0);
                    range.collapse(true);
                    const selection = window.getSelection();
                    selection.removeAllRanges();
                    selection.addRange(range);
                    return selection.anchorNode === node && selection.anchorOffset === 0;
                }
            }
            return false;
        }""",
        [text_id, text],
    )
    assert placed, f"Не удалось поставить caret в начало {text!r} блока {text_id}"


def _place_caret_in_text(page: Page, text_id: str, fragment: str, offset: int) -> None:
    """Place a collapsed caret inside an exact visible rich-text fragment."""
    placed = page.evaluate(
        """([textId, expectedFragment, expectedOffset]) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            if (!host) return false;
            const walker = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
            const nodes = [];
            while (walker.nextNode()) nodes.push(walker.currentNode);
            const fullText = nodes.map(node => node.textContent || '').join('');
            const fragmentStart = fullText.indexOf(expectedFragment);
            if (fragmentStart < 0 || expectedOffset > expectedFragment.length) return false;
            const target = fragmentStart + expectedOffset;
            let cursor = 0;
            for (const node of nodes) {
                const end = cursor + (node.textContent || '').length;
                if (target <= end) {
                    const position = target - cursor;
                    const range = document.createRange();
                    range.setStart(node, position);
                    range.collapse(true);
                    const selection = window.getSelection();
                    selection.removeAllRanges();
                    selection.addRange(range);
                    return selection.anchorNode === node && selection.anchorOffset === position;
                }
                cursor = end;
            }
            return false;
        }""",
        [text_id, fragment, offset],
    )
    assert placed, (
        f"Не удалось поставить caret в {fragment!r} offset={offset} блока {text_id}"
    )


def _empty_template_text_ids(payload: dict) -> list[str]:
    result: list[str] = []
    stack = [payload]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            is_template_text = (
                value.get("type") == "text"
                and bool(value.get("placeholder"))
                and any(key in value for key in ("oldId", "originalId", "isTemp"))
            )
            if is_template_text and not _document_text(value.get("value")).strip():
                result.append(str(value["id"]))
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return sorted(set(result))


def _filled_template_text_ids(payload: dict) -> list[str]:
    result: list[str] = []
    stack = [payload]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            if (
                value.get("type") == "text"
                and value.get("oldId")
                and _document_text(value.get("value")).strip()
            ):
                result.append(str(value["id"]))
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return sorted(set(result))


def _empty_original_template_text_ids(payload: dict) -> list[str]:
    return sorted(
        {
            str(item["id"])
            for item in _persisted_text_items(payload)
            if item.get("isTextToLorem") == "original"
            and not _document_text(item.get("value")).strip()
        }
    )


def _install_pdf_dom_capture(page: Page) -> None:
    page.evaluate(
        """() => {
            window.__qaPdfPrintCalls = 0;
            window.__qaPdfCapturedHtml = '';
            window.print = () => {
                window.__qaPdfCapturedHtml = document.documentElement.outerHTML;
                window.__qaPdfPrintCalls += 1;
                window.dispatchEvent(new Event('afterprint'));
            };
            window.open = () => {
                const printDocument = document.implementation.createHTMLDocument('qa-print-page');
                const markPrint = () => {
                    window.__qaPdfCapturedHtml = printDocument.documentElement.outerHTML;
                    window.__qaPdfPrintCalls += 1;
                    window.dispatchEvent(new Event('afterprint'));
                };
                return {
                    document: printDocument,
                    focus: () => undefined,
                    print: markPrint,
                    close: () => undefined,
                    addEventListener: (eventName, callback) => {
                        if (eventName === 'afterprint') setTimeout(callback, 0);
                    },
                    removeEventListener: () => undefined,
                };
            };
        }"""
    )


def _template_text_debug(payload: dict) -> list[dict]:
    result: list[dict] = []
    stack = [payload]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            if value.get("type") == "text" and value.get("placeholder"):
                result.append(
                    {
                        "id": value.get("id"),
                        "identity": {key: value.get(key) for key in ("oldId", "originalId", "isTemp") if key in value},
                        "valueType": type(value.get("value")).__name__,
                        "valueText": _document_text(value.get("value"))[:80],
                    }
                )
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return result[:20]


def _click_history_button(page: Page, name: str) -> None:
    button = page.get_by_role("button", name=name)
    expect(button).to_be_enabled(timeout=10_000)
    button.click()


def _apply_selected_text_style(page: Page, label: str) -> None:
    """Apply one inline style through the public toolbar/popover ARIA contract."""
    option = page.get_by_role("menuitemcheckbox", name=label)
    if not option.is_visible():
        _click_toolbar_button(page, "Text style")
    expect(option).to_be_visible(timeout=10_000)
    option.click(trial=True)
    option.click()


def _apply_selected_text_font_size(page: Page, value: str) -> None:
    """Apply font size for currently selected text range via text toolbar."""
    _click_toolbar_button(page, "Text style")
    font_size = page.get_by_role("menuitem", name="Set font size").locator("input")
    expect(font_size).to_be_visible(timeout=10_000)
    font_size.fill(value)
    font_size.press("Enter")


def _get_color_value(api_client, auth_token, presentation_id, color_key: str) -> str:
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    return str(payload.get("colors", {}).get(color_key, "")).upper()


def _normalize_mark_font_size(value: object) -> str:
    text = str(value or "")
    return text.removesuffix("px")


def _copy_text_style(page: Page) -> None:
    page.keyboard.press("Control+Alt+C")


def _paste_text_style(page: Page) -> None:
    page.keyboard.press("Control+Alt+V")


def _set_link_on_text_selection(page: Page, *, url: str, expected_text_id: str) -> None:
    """Create link mark on selected text and persist it."""
    _click_toolbar_button(page, "Toggle link")
    form = page.get_by_role("form", name="Link form")
    expect(form).to_be_visible(timeout=10_000)
    form.get_by_role("textbox", name="Link input").fill(url)
    submitted = page.evaluate(
        """() => {
            const form = document.querySelector('[role="form"][aria-label="Link form"]');
            if (!form) return false;
            form.requestSubmit();
            return true;
        }""",
    )
    assert submitted
    _wait_for_text_link_href(page, expected_text_id, url)


def _add_visible_template_with_text(page: Page) -> None:
    """Add the first public template preview that contains a text item."""
    templates = page.locator('[data-testid^="template-item-"]')
    if not any(template.is_visible() for template in templates.all()):
        show_templates = page.get_by_test_id("show-templates-btn")
        expect(show_templates).to_be_enabled(timeout=10_000)
        show_templates.click(trial=True)
        show_templates.click()
    expect(templates).not_to_have_count(0, timeout=20_000)
    for template in templates.all():
        if template.locator('#item_parent[data-type="text"]').count() == 0:
            continue
        expect(template).to_be_visible(timeout=10_000)
        template.click(trial=True)
        template.click()
        return
    raise AssertionError("Не найден доступный шаблон с текстовым блоком")


def _activate_slide_by_id(page: Page, slide_id: int) -> None:
    thumbnail = page.locator(f'div[data-id="{slide_id}"][data-order]:visible')
    expect(thumbnail).to_have_count(1, timeout=10_000)
    thumbnail.click()
    page.wait_for_function(
        """(expectedSlideId) => Number(window.__SLIDER_QA__?.getTextAriaSnapshot?.().slideId) === Number(expectedSlideId)""",
        arg=slide_id,
        timeout=10_000,
    )


def _prepare_blurred_text_change(
    page: Page,
    label: str,
    expected_type: str,
    text_value: str,
) -> tuple[str, str, str]:
    text_id = _create_text_block(page, label, expected_type)
    initial_value = f"{text_value} initial"
    changed_value = f"{text_value} changed"
    _type_and_save_text(page, text_id, initial_value)
    _replace_and_save_text(page, text_id, changed_value)
    return text_id, initial_value, changed_value


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-001: all text block types can be created and enter initial edit mode")
@pytest.mark.parametrize(("label", "expected_type", "text_value"), CREATE_TEXT_BLOCK_TYPES)
def test_editor_text_blocks_create_all_types_and_enter_initial_edit_mode(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    item = _assert_created_text_snapshot(authed_page, text_id, expected_type)
    assert item["selected"] is True
    assert item["editing"] is True
    authed_page.keyboard.insert_text(text_value)

    assert _snapshot_item(authed_page, text_id)["textType"] == expected_type
    expect(_text_editor(authed_page, text_id)).to_contain_text(text_value, timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-002: saved text block click enters edit mode")
@pytest.mark.parametrize(("label", "expected_type", "text_value"), SAVED_CLICK_BLOCK_TYPES)
def test_editor_text_blocks_saved_click_enters_edit_mode(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    _type_and_save_text(authed_page, text_id, text_value)

    item = _text_object(authed_page, text_id)
    _wait_for_text_object(authed_page, text_id)
    _click_locator_center(authed_page, item)
    _wait_for_snapshot_item_state(authed_page, text_id, expected_type=expected_type, selected=True, editing=True)
    assert _active_editor_id(authed_page) == text_id, "Клик по сохраненному текстовому блоку не активировал курсор"

    authed_page.keyboard.type(" active")
    expect(_text_editor(authed_page, text_id)).to_contain_text("active", timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-002e: Escape keeps the current text block in editing mode")
def test_editor_text_blocks_escape_keeps_current_editor_active(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(
        authed_page,
        ui_base_url,
        editor_text_blocks_presentation,
    )

    text_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.insert_text("Escape keeps editing")
    _wait_for_snapshot_item_state(
        authed_page,
        text_id,
        expected_type="main",
        selected=True,
        editing=True,
    )

    authed_page.keyboard.press("Escape")

    state = _wait_for_snapshot_item_state(
        authed_page,
        text_id,
        expected_type="main",
        selected=True,
        editing=True,
    )
    assert str(state["id"]) == str(text_id)
    assert _active_editor_id(authed_page) == text_id
    authed_page.keyboard.insert_text(" confirmed")
    expect(_text_editor(authed_page, text_id)).to_contain_text(
        "Escape keeps editing confirmed",
        timeout=10_000,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-003c: click on another saved text block activates its editor")
def test_editor_text_blocks_clicking_another_saved_block_activates_editing(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    first_id = _create_text_block(authed_page, "Заголовок", "title")
    _type_and_save_text(authed_page, first_id, "QA editor cross click title")
    second_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.type("QA editor cross click main")
    _wait_for_text_object_contains(authed_page, second_id, "QA editor cross click main")

    first_item = _text_object(authed_page, first_id)
    second_item = _text_object(authed_page, second_id)
    _wait_for_text_object(authed_page, first_id)
    _wait_for_text_object(authed_page, second_id)

    _click_locator_near_top_left(authed_page, first_item)
    _wait_for_snapshot_item_state(authed_page, first_id, expected_type="title", selected=True, editing=True)
    assert _active_editor_id(authed_page) == first_id, "Клик по первому блоку не активировал курсор"

    _click_locator_near_top_left(authed_page, second_item)
    _wait_for_snapshot_item_state(authed_page, second_id, expected_type="main", selected=True, editing=True)
    assert _active_editor_id(authed_page) == second_id, "Клик по другому блоку не переключил курсор на него"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-004: empty blocks follow the accepted blur policy")
@pytest.mark.parametrize(("label", "expected_type", "_text_value"), EMPTY_BLOCK_TYPES)
def test_editor_text_blocks_empty_non_template_block_follows_accepted_blur_policy(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    label,
    expected_type,
    _text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    _wait_for_editor_focus(authed_page, text_id)
    _click_board_outside_items(authed_page)
    if expected_type in {"list_bullet", "list_number"}:
        # Empty list blocks are intentional placeholders and remain available
        # for later input after focus leaves the block.
        _wait_for_text_object(authed_page, text_id)
        assert _text_object(authed_page, text_id).count() == 1
        assert _contains_text_item_id(
            get_presentation_json(api_client, auth_token, editor_text_blocks_presentation),
            text_id,
        )
        assert_editor_health(authed_page, failures, console)
        return

    try:
        authed_page.wait_for_function(
            """(textId) => {
                const inSnapshot = window.__SLIDER_QA__?.getTextAriaSnapshot?.()
                    ?.items.some((item) => String(item.id) === String(textId));
                const inDom = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
                return !inSnapshot && !inDom;
            }""",
            arg=text_id,
            timeout=10_000,
        )
    except PlaywrightTimeoutError as exc:
        state = authed_page.evaluate(
            """(textId) => ({
                snapshot: window.__SLIDER_QA__?.getTextAriaSnapshot?.().items
                    .find((item) => String(item.id) === String(textId)) ?? null,
                inDom: Boolean(document.querySelector(`#editorLayer [data-text-id="${textId}"]`)),
            })""",
            text_id,
        )
        persisted = _contains_text_item_id(
            get_presentation_json(
                api_client,
                auth_token,
                editor_text_blocks_presentation,
            ),
            text_id,
        )
        raise
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-005: text toolbar state is exposed through ARIA snapshot")
@pytest.mark.parametrize(
    (
        "label",
        "expected_type",
        "bullet_pressed",
        "ordered_pressed",
        "indent_disabled",
        "dedent_disabled",
        "copy_format_visible",
    ),
    TEXT_TOOLBAR_EXPECTATIONS,
)
def test_editor_text_blocks_toolbar_state_uses_accessible_contracts(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    bullet_pressed,
    ordered_pressed,
    indent_disabled,
    dedent_disabled,
    copy_format_visible,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    item = _assert_created_text_snapshot(authed_page, text_id, expected_type)

    assert _toolbar_button(item, "Toggle bullet list").get("pressed") is bullet_pressed
    assert _toolbar_button(item, "Toggle ordered list").get("pressed") is ordered_pressed
    toolbar_names = {button["name"] for button in item["toolbar"]["buttons"]}
    if indent_disabled:
        assert "Indent list" not in toolbar_names
    else:
        assert _toolbar_button(item, "Indent list").get("disabled") is False
    if dedent_disabled:
        assert "Dedent list" not in toolbar_names
    else:
        assert _toolbar_button(item, "Dedent list").get("disabled") is False
    for required_button in (
        "Set font size",
        "Toggle color",
        "Text style",
        "Toggle text align",
        "Toggle link",
        "Toggle text ai",
    ):
        _toolbar_button(item, required_button)
    if copy_format_visible is True:
        assert _toolbar_button(item, "Copy format").get("disabled") is not True

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-005c: list text blocks hide copy format in the toolbar")
@pytest.mark.parametrize(("label", "expected_type"), COPY_FORMAT_INLINE_LIST_BLOCK_TYPES)
def test_editor_text_blocks_list_content_hides_copy_format_toolbar_action(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    item = _assert_created_text_snapshot(authed_page, text_id, expected_type)

    toolbar_buttons = {button["name"]: button for button in item["toolbar"]["buttons"]}
    assert "Copy format" not in toolbar_buttons
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-006: undo and redo restore the latest saved text edit")
@pytest.mark.parametrize(("label", "expected_type", "text_value"), TEXT_BLOCK_TYPES)
def test_editor_text_blocks_undo_redo_in_edit_mode_restores_text_content(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    text_value,
):
    """Header history rolls back and restores the latest saved text edit."""
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    base_value = f"{text_value} base"
    suffix = " undo redo delta"
    _type_and_save_text(authed_page, text_id, base_value)
    _focus_text_editor_for_typing(authed_page, text_id)
    authed_page.keyboard.press("End")
    authed_page.keyboard.type(suffix)
    _click_near_text_block_outside_selection(authed_page, text_id)
    _wait_for_text_object_contains(authed_page, text_id, base_value + suffix)

    _click_history_button(authed_page, "Undo action")
    _wait_for_text_object_contains(authed_page, text_id, base_value)
    expect(_text_object(authed_page, text_id)).not_to_contain_text(suffix.strip())

    _click_history_button(authed_page, "Redo action")
    _wait_for_text_object_contains(authed_page, text_id, base_value + suffix)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("MAN-EDITOR-TEXT-UNDO-HEADER-001: header undo/redo after blur restores saved text content")
@pytest.mark.parametrize(("label", "expected_type", "text_value"), TEXT_BLOCK_TYPES)
def test_editor_text_blocks_header_undo_redo_after_blur_restores_text_content(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id, initial_value, changed_value = _prepare_blurred_text_change(
        authed_page,
        label,
        expected_type,
        text_value,
    )
    _click_history_button(authed_page, "Undo action")
    _wait_for_text_object_contains(authed_page, text_id, initial_value)
    _click_history_button(authed_page, "Redo action")
    _wait_for_text_object_contains(authed_page, text_id, changed_value)

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("MAN-EDITOR-TEXT-UNDO-KEYBOARD-001: keyboard undo/redo after blur restores saved text content")
@pytest.mark.parametrize(("label", "expected_type", "text_value"), TEXT_BLOCK_TYPES)
def test_editor_text_blocks_keyboard_undo_redo_after_blur_restores_text_content(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id, initial_value, changed_value = _prepare_blurred_text_change(
        authed_page,
        label,
        expected_type,
        text_value,
    )
    authed_page.keyboard.press("ControlOrMeta+Z")
    _wait_for_text_object_contains(authed_page, text_id, initial_value)
    authed_page.keyboard.press("ControlOrMeta+Y")
    _wait_for_text_object_contains(authed_page, text_id, changed_value)

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("MAN-EDITOR-TEXT-EDIT-PERSISTENCE-001: blur save keeps text content and allows re-edit")
@pytest.mark.parametrize(("label", "expected_type", "text_value"), TEXT_BLOCK_TYPES)
def test_editor_text_blocks_blur_save_keeps_text_content(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    saved_value = f"{text_value} blur persistence"
    _type_and_save_text(authed_page, text_id, saved_value)

    item = _snapshot_item(authed_page, text_id)
    assert item["textType"] == expected_type
    assert item["editing"] is False
    _focus_text_editor_for_typing(authed_page, text_id)
    _wait_for_text_object_contains(authed_page, text_id, saved_value)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("MAN-EDITOR-TEXT-RELOAD-PERSISTENCE-001: blur save and reload keep text content")
@pytest.mark.parametrize(("label", "expected_type", "text_value"), TEXT_BLOCK_TYPES)
def test_editor_text_blocks_blur_save_and_reload_keep_text_content(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    label,
    expected_type,
    text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    saved_value = f"{text_value} reload persistence"
    _type_and_save_text(authed_page, text_id, saved_value)
    _wait_for_text_object_contains(authed_page, text_id, saved_value)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda payload: _tree_contains_text(payload, saved_value),
        description=f"текст {saved_value!r} сохранён до reload",
        timeout_ms=60_000,
    )

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_text_object_contains(authed_page, text_id, saved_value)
    assert _snapshot_item(authed_page, text_id)["textType"] == expected_type
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-008: list indentation is clamped at L3")
@pytest.mark.parametrize(("label", "expected_type"), LIST_CLAMP_BLOCK_TYPES)
def test_editor_text_blocks_list_tab_indent_is_clamped_at_l3(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    editor = _text_editor(authed_page, text_id)
    authed_page.keyboard.type("L3 clamp")

    for _ in range(3):
        authed_page.keyboard.press("Tab")

    expect(editor.locator('li[aria-level="3"]').first).to_be_visible(timeout=10_000)
    assert max(_list_indent_values(authed_page, text_id)) == 2
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-009: empty list item Enter exits or dedents list")
@pytest.mark.parametrize(("label", "expected_type"), LIST_EMPTY_ENTER_BLOCK_TYPES)
def test_editor_text_blocks_enter_on_empty_list_item_exits_or_dedents_list(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_two_item_list(authed_page, label, expected_type)
    authed_page.keyboard.press("Enter")

    authed_page.wait_for_function(
        """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            return Boolean(host && host.querySelectorAll('li[aria-level]').length === 1);
        }""",
        arg=text_id,
        timeout=10_000,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-010: list Shift+Tab dedents a nested item")
@pytest.mark.parametrize(("label", "expected_type"), LIST_SHIFT_TAB_BLOCK_TYPES)
def test_editor_text_blocks_list_shift_tab_dedents_nested_item(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_two_item_list(authed_page, label, expected_type)
    authed_page.keyboard.press("Tab")
    authed_page.keyboard.type("Nested item")
    _wait_for_list_indent_values(authed_page, text_id, [0, 1])

    authed_page.keyboard.press("Shift+Tab")
    _wait_for_list_indent_values(authed_page, text_id, [0, 0])

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-011: list toolbar indent and dedent change item level")
@pytest.mark.parametrize(("label", "expected_type"), LIST_TOOLBAR_INDENT_BLOCK_TYPES)
def test_editor_text_blocks_toolbar_indent_and_dedent_change_list_level(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_two_item_list(authed_page, label, expected_type)
    authed_page.keyboard.type("Toolbar item")
    _wait_for_list_indent_values(authed_page, text_id, [0, 0])

    _click_toolbar_button(authed_page, "Indent list")
    _wait_for_list_indent_values(authed_page, text_id, [0, 1])
    _click_toolbar_button(authed_page, "Dedent list")
    _wait_for_list_indent_values(authed_page, text_id, [0, 0])

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-013: paragraph Enter then Tab inserts tabulation")
def test_editor_text_blocks_paragraph_enter_then_tab_inserts_tabulation(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.type("First line")
    authed_page.keyboard.press("Enter")
    _wait_for_editor_focus(authed_page, text_id)
    authed_page.keyboard.press("Tab")

    _wait_for_tabulation_count(authed_page, text_id, 1)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-014: paragraph and heading Tab insert tabulation")
@pytest.mark.parametrize(("label", "expected_type", "_text_value"), PARAGRAPH_AND_HEADING_TAB_TYPES)
def test_editor_text_blocks_paragraph_and_heading_tab_insert_tabulation(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    _text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    authed_page.keyboard.type("ab")
    authed_page.keyboard.press("ArrowLeft")
    authed_page.keyboard.press("Tab")

    _wait_for_tabulation_count(authed_page, text_id, 1)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-015: four spaces create tabulation outside lists")
@pytest.mark.parametrize(("label", "expected_type", "_text_value"), PARAGRAPH_AND_HEADING_TAB_TYPES)
@pytest.mark.xfail(
    strict=True,
    raises=FourSpaceTabulationDefect,
    reason="BUG-24182-FOUR-SPACES-TABULATION: four spaces remain literal",
)
def test_editor_text_blocks_four_spaces_create_tabulation_outside_lists(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    _text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    authed_page.keyboard.type("word    ")

    try:
        _wait_for_tabulation_count(authed_page, text_id, 1)
    except PlaywrightTimeoutError as exc:
        literal = _text_editor(authed_page, text_id).inner_text()
        if literal.endswith("    "):
            raise FourSpaceTabulationDefect(
                "Четыре пробела остались literal и не создали tabulation 2em"
            ) from exc
        raise
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-016: link popover exposes accessible controls")
@pytest.mark.parametrize(("label", "expected_type", "_text_value"), LINK_POPOVER_BLOCK_TYPES)
def test_editor_text_blocks_link_popover_exposes_accessible_controls(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    _text_value,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    authed_page.keyboard.type("link target")
    _click_toolbar_button(authed_page, "Toggle link")

    form = authed_page.get_by_role("form", name="Link form")
    expect(form).to_be_visible(timeout=10_000)
    link_input = form.get_by_role("textbox", name="Link input")
    expect(link_input).to_be_visible(timeout=10_000)
    expect(link_input).to_be_editable(timeout=10_000)
    save_button = form.get_by_role("button", name="Save link")
    expect(save_button).to_be_visible(timeout=10_000)
    expect(save_button).to_have_attribute("aria-disabled", "true", timeout=10_000)

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-017: link popover saves a link for selected text")
@pytest.mark.parametrize(
    ("label", "expected_type", "text_value", "link_value", "href_part"),
    LINK_SAVE_BLOCK_TYPES,
)
def test_editor_text_blocks_link_popover_saves_link_for_selected_text(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
    text_value,
    link_value,
    href_part,
    api_client,
    auth_token,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    authed_page.keyboard.type(text_value)
    _wait_for_text_object_contains(authed_page, text_id, text_value)
    _text_editor(authed_page, text_id).select_text()
    _click_toolbar_button(authed_page, "Toggle link")

    form = authed_page.get_by_role("form", name="Link form")
    expect(form).to_be_visible(timeout=10_000)
    link_input = form.get_by_role("textbox", name="Link input")
    link_input.fill(link_value)
    save_button = form.get_by_role("button", name="Save link")
    expect(save_button).to_be_enabled(timeout=10_000)
    submitted = authed_page.evaluate(
        """() => {
            const form = document.querySelector('[role="form"][aria-label="Link form"]');
            if (!form) return false;
            form.requestSubmit();
            return true;
        }"""
    )
    assert submitted, "Форма ссылки исчезла до отправки"

    _wait_for_text_link_href(authed_page, text_id, href_part)
    assert _snapshot_item(authed_page, text_id)["textType"] == expected_type
    _click_near_text_block_outside_selection(authed_page, text_id)
    wait_for_presentation_json(
        authed_page, api_client, auth_token, editor_text_blocks_presentation,
        lambda payload: _contains_text_item_id(payload, text_id)
        and _tree_contains_text(_persisted_text_item(payload, text_id).get("value"), href_part),
        description="href сохранён в серверном документе, а не только в DOM",
        timeout_ms=60_000,
    )
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_text_link_href(authed_page, text_id, href_part)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-017c: a new link uses theme background2 by default")
def test_editor_text_blocks_new_link_uses_background2_color(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.type("Background2 link")
    _text_editor(authed_page, text_id).select_text()
    _click_toolbar_button(authed_page, "Toggle link")
    form = authed_page.get_by_role("form", name="Link form")
    form.get_by_role("textbox", name="Link input").fill("https://example.com/background2")
    submitted = authed_page.evaluate(
        """() => {
            const form = document.querySelector('[role="form"][aria-label="Link form"]');
            if (!form) return false;
            form.requestSubmit();
            return true;
        }"""
    )
    assert submitted
    _wait_for_text_link_href(authed_page, text_id, "example.com/background2")
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda value: _contains_text_item_id(value, text_id),
        description="новая ссылка сохранена до проверки theme color",
        timeout_ms=60_000,
    )
    actual = _text_editor(authed_page, text_id).evaluate(
        "node => getComputedStyle(node).getPropertyValue('--link-color').trim()"
    )
    expected = str(payload["colors"]["background2"])
    if actual.lower() != expected.lower():
        raise LinkDefaultColorDefect(
            f"Новая ссылка использует {actual}, theme background2={expected}"
        )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.label("source_task", "28564")
@allure.story("HTML/Word clipboard payload is sanitized before persistence")
@pytest.mark.parametrize(
    "rich_html,plain_text,expected_tokens,forbidden_fragments",
    RICH_CLIPBOARD_SANITIZATION_CASES,
)
def test_editor_text_blocks_rich_clipboard_html_is_sanitized_and_persists(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    rich_html,
    plain_text,
    expected_tokens,
    forbidden_fragments,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(
        authed_page, ui_base_url, presentation_id
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "clipboard target")
    _focus_text_editor_for_typing(authed_page, text_id)
    authed_page.keyboard.press("ControlOrMeta+A")

    authed_page.evaluate(
        """async ({html, plain}) => {
            const item = new ClipboardItem({
                'text/html': new Blob([html], {type: 'text/html'}),
                'text/plain': new Blob([plain], {type: 'text/plain'}),
            });
            await navigator.clipboard.write([item]);
        }""",
        {"html": rich_html, "plain": plain_text},
    )
    authed_page.keyboard.press("ControlOrMeta+V")

    editor = _text_editor(authed_page, text_id)
    for index, token in enumerate(expected_tokens):
        expect(editor).to_contain_text(token, timeout=15_000 if index == 0 else 5_000)
    assert all(fragment not in editor.inner_text() for fragment in forbidden_fragments)
    assert editor.locator("script, iframe, object, embed").count() == 0
    assert authed_page.evaluate("() => window.__sliderQaXss") is None

    _click_near_text_block_outside_selection(authed_page, text_id)
    _wait_for_editor_blur(authed_page, text_id)

    def sanitized_clipboard_value_is_persisted(payload: dict) -> bool:
        try:
            value = _persisted_text_item(payload, text_id).get("value")
        except AssertionError:
            return False
        text = _document_text(value)
        return all(token in text for token in expected_tokens)

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        sanitized_clipboard_value_is_persisted,
        description="санитизированный clipboard HTML сохранён",
    )
    persisted_item = _persisted_text_item(persisted, text_id)
    serialized = json.dumps(persisted_item, ensure_ascii=False)
    assert all(fragment not in serialized for fragment in forbidden_fragments)

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    reloaded = _text_editor(authed_page, text_id)
    for token in expected_tokens:
        expect(reloaded).to_contain_text(token)
    assert all(fragment not in reloaded.inner_text() for fragment in forbidden_fragments)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.label("source_task", "24182")
@allure.story("вставка URL создаёт ссылку с цветом темы и сохраняется после reload")
def test_editor_text_blocks_pasted_url_uses_background2_after_reload(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    href = "https://example.com/released-clipboard-link"
    before_ids = {str(item["id"]) for item in _text_aria_snapshot(authed_page)["items"]}
    authed_page.locator("#boardContainer").click(position={"x": 20, "y": 20})
    authed_page.evaluate("text => navigator.clipboard.writeText(text)", href)
    authed_page.keyboard.press("ControlOrMeta+V")
    authed_page.wait_for_function(
        "before => window.__SLIDER_QA__.getTextAriaSnapshot().items.some(item => !before.includes(String(item.id)))",
        arg=list(before_ids),
        timeout=15_000,
    )
    added = [item for item in _text_aria_snapshot(authed_page)["items"] if str(item["id"]) not in before_ids]
    assert len(added) == 1, added
    text_id = str(added[0]["id"])

    def persisted_link(payload):
        return any(
            str(item.get("id")) == text_id
            and item.get("link") == href
            and item.get("color") == "background2"
            for slide in payload.get("slides", [])
            for item in slide.get("items", [])
        )

    authed_page.keyboard.press("ControlOrMeta+S")
    saved = wait_for_presentation_json(
        authed_page, api_client, auth_token, presentation_id, persisted_link,
        description="вставленный URL и background2 сохранены сервером",
    )
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    editor = _text_editor(authed_page, text_id)
    expect(editor).to_contain_text(href)
    actual = editor.evaluate("node => getComputedStyle(node).getPropertyValue('--link-color').trim()")
    assert actual.lower() == str(saved["colors"]["background2"]).lower()
    assert persisted_link(get_presentation_json(api_client, auth_token, presentation_id))
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-018: Tab inside list item must not insert inline tabulation")
@pytest.mark.parametrize(("label", "expected_type"), LIST_BLOCK_TYPES)
def test_editor_text_blocks_tab_inside_list_item_does_not_insert_tabulation(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    editor = _text_editor(authed_page, text_id)
    authed_page.keyboard.type("ab")
    authed_page.keyboard.press("ArrowLeft")
    authed_page.keyboard.press("Tab")

    expect(editor.locator('span[data-type="tabulation"]')).to_have_count(0, timeout=5_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-019: heading list stays at L1 and Enter creates a paragraph")
def test_editor_text_blocks_heading_list_rejects_nested_level_and_enter_exits_list(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, "Заголовок", "title")
    _click_toolbar_button(authed_page, "Toggle bullet list")
    authed_page.keyboard.type("Heading list item")
    _wait_for_list_items_count(authed_page, text_id, 1)

    authed_page.keyboard.press("Tab")
    _wait_for_list_indent_values(authed_page, text_id, [0])

    authed_page.keyboard.press("Enter")
    authed_page.wait_for_function(
        """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            if (!host) return false;
            return host.querySelectorAll('li[aria-level]').length === 1
                && host.querySelectorAll('p').length >= 1;
        }""",
        arg=text_id,
        timeout=10_000,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-020: Backspace at line start dedents L2 and removes the L1 marker")
@pytest.mark.parametrize(("label", "expected_type"), LIST_SHIFT_TAB_BLOCK_TYPES)
def test_editor_text_blocks_backspace_at_start_dedents_then_removes_marker(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    authed_page.keyboard.type("Root")
    authed_page.keyboard.press("Enter")
    authed_page.keyboard.type("Child")
    authed_page.keyboard.press("Tab")
    _wait_for_list_indent_values(authed_page, text_id, [0, 1])
    authed_page.wait_for_timeout(500)

    _place_caret_at_text_start(authed_page, text_id, "Child")
    authed_page.keyboard.press("Backspace")
    authed_page.wait_for_timeout(300)
    _wait_for_list_indent_values(authed_page, text_id, [0, 0])

    authed_page.keyboard.press("Backspace")
    authed_page.wait_for_function(
        """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            return Boolean(host
                && host.querySelectorAll('li[aria-level]').length === 1
                && host.textContent?.includes('Child'));
        }""",
        arg=text_id,
        timeout=10_000,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-021: L1-L3 hierarchy survives save and reload as JSON doc content")
@pytest.mark.parametrize(("label", "expected_type"), LIST_SHIFT_TAB_BLOCK_TYPES)
def test_editor_text_blocks_nested_hierarchy_survives_save_and_reload(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    authed_page.keyboard.type("Level one")
    authed_page.keyboard.press("Enter")
    authed_page.keyboard.type("Level two")
    authed_page.keyboard.press("Tab")
    authed_page.keyboard.press("Enter")
    authed_page.keyboard.type("Level three")
    authed_page.keyboard.press("Tab")
    _wait_for_list_indent_values(authed_page, text_id, [0, 1, 2])
    _click_near_text_block_outside_selection(authed_page, text_id)
    _wait_for_editor_blur(authed_page, text_id)

    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda value: all(_tree_contains_text(value, text) for text in ("Level one", "Level two", "Level three")),
        description="трёхуровневый список сохранён в presentation JSON",
        timeout_ms=60_000,
    )
    persisted = _persisted_text_item(payload, text_id)
    assert isinstance(persisted.get("value"), (dict, list)), (
        f"Text value должен сохраняться как JSON document, actual={type(persisted.get('value')).__name__}"
    )

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_list_indent_values(authed_page, text_id, [0, 1, 2])
    assert _tree_contains_text(get_presentation_json(api_client, auth_token, editor_text_blocks_presentation), "Level three")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-021a: nested list marker types alternate by level")
@pytest.mark.parametrize(("label", "expected_type"), LIST_SHIFT_TAB_BLOCK_TYPES)
@pytest.mark.xfail(
    strict=True,
    raises=ListMarkerAlternationDefect,
    reason="BUG-24182-LIST-MARKER-ALTERNATION: L1-L3 use the same marker style",
)
def test_editor_text_blocks_nested_marker_types_alternate_and_persist(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(
        authed_page,
        ui_base_url,
        editor_text_blocks_presentation,
    )
    text_id = _create_text_block(authed_page, label, expected_type)
    authed_page.keyboard.type("Level one")
    authed_page.keyboard.press("Enter")
    authed_page.keyboard.type("Level two")
    authed_page.keyboard.press("Tab")
    authed_page.keyboard.press("Enter")
    authed_page.keyboard.type("Level three")
    authed_page.keyboard.press("Tab")
    _wait_for_list_indent_values(authed_page, text_id, [0, 1, 2])
    expected_styles = (
        ["disc", "circle", "square"]
        if expected_type == "list_bullet"
        else ["decimal", "lower-alpha", "lower-roman"]
    )
    actual_styles = _list_style_types(authed_page, text_id)
    if actual_styles != expected_styles:
        raise ListMarkerAlternationDefect(
            f"{expected_type}: expected={expected_styles}, actual={actual_styles}"
        )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-LEGACY-SAVE: старые подсказки не блокируют сохранение и выход")
@pytest.mark.parametrize("edited_id", ["1001", "1002"], ids=["title-plain", "main-html"])
@pytest.mark.parametrize("template_encoding", ["array", "json-string"])
def test_editor_text_blocks_legacy_placeholders_save_exit_and_reload(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    edited_id,
    template_encoding,
):
    """Миграция пустых legacy-блоков не сериализует их runtime DOM refs."""
    page = authed_page
    presentation_id = editor_text_blocks_presentation
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    slide = payload["slides"][0]
    items = []
    for index, text_type in enumerate(("title", "main")):
        items.append({
            "id": 1001 + index, "slideId": slide["id"], "type": "text",
            "textType": text_type, "value": "", "isTemp": True,
            "oldId": f"1_{576 + index}", "isTextToLorem": "temp_original",
            "isClickToEdit": False, "isEditable": True, "newItem": False,
            "placeholder": (
                "QA legacy title\n"
                if index == 0
                else "QA legacy <div>main</div>\r\n"
            ),
            "left": 120, "top": 140 + index * 220, "width": 845, "height": 154,
            "zIndex": index + 1, "angle": 0, "transform": "rotate(0deg)",
            "fontFamily": None, "fontSize": 64 if index == 0 else 24,
            "fontWeight": None, "color": "#000000", "textAlign": "left",
            "letterSpacing": 0, "lineHeight": 1.2, "opacity": 1,
            "groupId": None, "parentId": None, "offset": {},
            "propHeight": 0, "propLeft": 0, "propTop": 0, "propWidth": 0,
            "resize": {"sides": "side", "type": "ordinary"},
            "stroke": {"color": "transparent", "width": 0},
            "shadow": {"opacity": 0.2, "type": "none", "value": "unset"},
            "options": ["font", "textAlign", "bold", "opacity", "shadow"],
        })
    slide["items"] = items
    slide["itemCount"] = 2
    slide["maxLayer"] = 2
    payload["slides"] = [slide]
    payload["maxId"] = 1002
    payload["groupedItems"] = {}
    templates = [copy.deepcopy(slide)]
    payload["templateList"] = (
        json.dumps(templates, ensure_ascii=False)
        if template_encoding == "json-string" else templates
    )
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    prepared = get_presentation_json(api_client, auth_token, presentation_id)
    assert isinstance(prepared["templateList"], str if template_encoding == "json-string" else list)

    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    _open_text_blocks_editor(page, ui_base_url, presentation_id)
    for item in items:
        textbox = page.locator(f'#editorLayer [role="textbox"][data-text-id="{item["id"]}"]')
        expect(textbox).to_have_attribute("aria-placeholder", re.compile("QA legacy"))
        expect(textbox).to_have_text("")

    # У кнопки нет accessible name; привязка к уникальному полю заголовка
    # не зависит от хешированных CSS-классов и подтверждается tooltip.
    back = page.locator("#editContent").locator("xpath=preceding-sibling::div").get_by_role("button")
    expect(back).to_have_count(1)
    back.hover()
    expect(page.get_by_text("Назад", exact=True)).to_be_visible()
    back.click()
    expect(page).to_have_url(re.compile(r"/dashboard/presentations(?:\?.*)?$"), timeout=30_000)

    _open_text_blocks_editor(page, ui_base_url, presentation_id)
    _focus_text_editor_for_typing(page, edited_id)
    expected_text = f"Сохранённый legacy текст {edited_id}"
    with page.expect_response(
        lambda response: response.url.split("?")[0].endswith("/api/rest_presentation")
        and response.request.method == "POST"
        and response.request.post_data_json.get("mode") == "set",
        timeout=30_000,
    ) as saved:
        page.keyboard.insert_text(expected_text)
        back.click()
    assert saved.value.ok
    assert saved.value.json().get("success") is True
    expect(page).to_have_url(re.compile(r"/dashboard/presentations(?:\?.*)?$"), timeout=30_000)

    persisted = get_presentation_json(api_client, auth_token, presentation_id)
    assert _tree_contains_text(_persisted_text_item(persisted, edited_id)["value"], expected_text)
    assert len(persisted["slides"]) == 1
    assert {str(item["id"]) for item in persisted["slides"][0]["items"]} == {"1001", "1002"}
    saved_templates = persisted["templateList"]
    if isinstance(saved_templates, str):
        saved_templates = json.loads(saved_templates)
    assert len(saved_templates) == len(templates)
    assert [template["id"] for template in saved_templates] == [template["id"] for template in templates]
    saved_placeholders = [
        _document_text(item["placeholder"])
        for item in saved_templates[0]["items"]
    ]
    assert saved_placeholders == ["QA legacy title", "QA legacymain"]
    assert not any("<div" in value or "<br" in value for value in saved_placeholders)
    _open_text_blocks_editor(page, ui_base_url, presentation_id)
    _wait_for_text_object_contains(page, edited_id, expected_text)
    page.reload(wait_until="domcontentloaded")
    _wait_for_text_object_contains(page, edited_id, expected_text)
    untouched_id = "1002" if edited_id == "1001" else "1001"
    untouched = page.locator(f'#editorLayer [role="textbox"][data-text-id="{untouched_id}"]')
    expect(untouched).to_have_text("")
    expect(untouched).to_have_attribute("aria-placeholder", re.compile("QA legacy"))
    assert not [error for error in errors if "circular" in error.lower()], errors


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-LEGACY-MATRIX: legacy HTML is normalized without visible tags")
@pytest.mark.parametrize("legacy_value,text_type,expected_text", LEGACY_TEMPLATE_HTML_CASES)
def test_editor_text_blocks_legacy_html_matrix_is_normalized_and_persists(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    new_context,
    legacy_value,
    text_type,
    expected_text,
):
    presentation_id = editor_text_blocks_presentation
    _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(
        authed_page,
        "Заголовок" if text_type == "title" else "Основной текст",
        text_type,
    )
    _type_and_save_text(authed_page, text_id, "legacy matrix seed")
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda value: _tree_contains_text(value, "legacy matrix seed"),
        description="seed перед legacy HTML matrix сохранён",
    )
    item = _persisted_text_item(payload, text_id)
    item["textType"] = text_type
    item["value"] = legacy_value
    item["placeholder"] = {"type": "doc", "attrs": {"textType": text_type}, "content": []}
    payload["templateList"] = [copy.deepcopy(payload["slides"][0])]
    authed_page.goto("about:blank")
    set_presentation_json(api_client, auth_token, presentation_id, payload)

    page = new_context(storage_state=authed_page.context.storage_state()).new_page()
    failures, console = _open_text_blocks_editor(page, ui_base_url, presentation_id)
    editor = _text_editor(page, text_id)
    expect(editor).to_have_text(expected_text, timeout=15_000)
    expect(editor).not_to_contain_text("<div")
    expect(editor).not_to_contain_text("<br")
    expect(editor).not_to_contain_text("<span")
    if "<b>" in legacy_value:
        expect(editor.locator("strong")).to_contain_text("Bold")
        expect(editor.locator("em")).to_contain_text("Italic")
        expect(editor.locator("u")).to_contain_text("Underlined")

    _focus_text_editor_for_typing(page, text_id)
    focused = _wait_for_snapshot_item_state(page, text_id, selected=True, editing=True)
    assert focused["editing"] is True
    text_after_focus = editor.inner_text().replace("\n", "")
    page.keyboard.press("End")
    page.keyboard.insert_text(" saved")
    page.wait_for_timeout(500)
    text_after_input = editor.inner_text().replace("\n", "")
    expect(editor).to_have_text(f"{text_after_focus} saved", timeout=10_000)
    assert _snapshot_item(page, text_id)["editing"] is True
    _click_near_text_block_outside_selection(page, text_id)
    blurred = _wait_for_snapshot_item_state(page, text_id, editing=False)
    assert blurred["editing"] is False

    back = page.locator("#editContent").locator("xpath=preceding-sibling::div").get_by_role("button")
    expect(back).to_have_count(1)
    with page.expect_response(
        lambda response: response.url.split("?")[0].endswith("/api/rest_presentation")
        and response.request.method == "POST"
        and response.request.post_data_json.get("mode") == "set",
        timeout=30_000,
    ) as saved:
        back.click()
    assert saved.value.ok
    assert saved.value.json().get("success") is True
    expect(page).to_have_url(re.compile(r"/dashboard/presentations(?:\?.*)?$"), timeout=30_000)

    persisted = get_presentation_json(api_client, auth_token, presentation_id)
    expected_saved_text = f"{expected_text} saved"
    actual_saved_text = _document_text(_persisted_text_item(persisted, text_id).get("value"))
    assert actual_saved_text == expected_saved_text
    persisted_value = _persisted_text_item(persisted, text_id)["value"]
    assert not isinstance(persisted_value, str)
    assert "<" not in _document_text(persisted_value)
    _open_text_blocks_editor(page, ui_base_url, presentation_id)
    expect(_text_editor(page, text_id)).to_have_text(expected_saved_text, timeout=15_000)
    page.reload(wait_until="domcontentloaded")
    expect(_text_editor(page, text_id)).to_have_text(expected_saved_text, timeout=15_000)
    assert_editor_health(page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-LEGACY-NEWLINE: terminal newline does not add a visual row")
@pytest.mark.parametrize(
    "legacy_value,control_value,text_type,structure_selector,expected_structure_count",
    TRAILING_NEWLINE_CASES,
)
def test_editor_text_blocks_trailing_newline_has_control_geometry_and_persists(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    new_context,
    legacy_value,
    control_value,
    text_type,
    structure_selector,
    expected_structure_count,
):
    presentation_id = editor_text_blocks_presentation
    _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    trailing_id = _create_text_block(authed_page, text_type, text_type)
    _type_and_save_text(authed_page, trailing_id, "trailing newline seed")
    control_id = _create_text_block(authed_page, text_type, text_type)
    _type_and_save_text(authed_page, control_id, "control seed")

    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda value: _tree_contains_text(value, "trailing newline seed")
        and _tree_contains_text(value, "control seed"),
        description="оба paired newline блока сохранены",
    )
    for index, (text_id, value) in enumerate(
        ((trailing_id, legacy_value), (control_id, control_value))
    ):
        item = _persisted_text_item(payload, text_id)
        item["textType"] = text_type
        item["value"] = copy.deepcopy(value)
        item["placeholder"] = {"type": "doc", "attrs": {"textType": text_type}, "content": []}
        item["top"] = 120 + index * 260
        item["width"] = 640
        item["height"] = 180
    payload["templateList"] = [copy.deepcopy(payload["slides"][0])]
    authed_page.goto("about:blank")
    set_presentation_json(api_client, auth_token, presentation_id, payload)

    page = new_context(storage_state=authed_page.context.storage_state()).new_page()
    failures, console = _open_text_blocks_editor(page, ui_base_url, presentation_id)
    trailing = _text_editor(page, trailing_id)
    control = _text_editor(page, control_id)
    expected_text = _document_text(control_value).replace("\r", "").replace("\n", "")
    expect(trailing).to_have_text(expected_text, timeout=15_000)
    expect(control).to_have_text(expected_text, timeout=15_000)
    expect(trailing.locator(structure_selector)).to_have_count(expected_structure_count)
    expect(control.locator(structure_selector)).to_have_count(expected_structure_count)
    trailing_box = trailing.bounding_box()
    control_box = control.bounding_box()
    assert trailing_box and control_box
    assert abs(trailing_box["height"] - control_box["height"]) <= 1.0, (
        f"Terminal newline изменила высоту {text_type}: "
        f"trailing={trailing_box['height']}, control={control_box['height']}"
    )

    _focus_text_editor_for_typing(page, trailing_id)
    trailing.locator(":scope > *").last.click()
    page.keyboard.press("End")
    page.keyboard.insert_text(" saved")
    _click_near_text_block_outside_selection(page, trailing_id)
    _wait_for_snapshot_item_state(page, trailing_id, editing=False)
    back = page.locator("#editContent").locator("xpath=preceding-sibling::div").get_by_role("button")
    with page.expect_response(
        lambda response: response.url.split("?")[0].endswith("/api/rest_presentation")
        and response.request.method == "POST"
        and response.request.post_data_json.get("mode") == "set",
        timeout=30_000,
    ) as saved:
        back.click()
    assert saved.value.ok

    persisted = get_presentation_json(api_client, auth_token, presentation_id)
    persisted_value = _persisted_text_item(persisted, trailing_id)["value"]
    assert not isinstance(persisted_value, str)
    persisted_text = _document_text(persisted_value)
    assert persisted_text.replace(" saved", "") == expected_text
    assert persisted_text.count(" saved") == 1
    _open_text_blocks_editor(page, ui_base_url, presentation_id)
    expect(_text_editor(page, trailing_id)).to_contain_text("saved", timeout=15_000)
    page.reload(wait_until="domcontentloaded")
    expect(_text_editor(page, trailing_id)).to_contain_text("saved", timeout=15_000)
    assert_editor_health(page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("Complex legacy presentation preserves text and neighbouring objects")
@pytest.mark.parametrize("source_id,minimum_type_counts", COMPLEX_LEGACY_PRESENTATIONS)
def test_editor_complex_legacy_copy_preserves_geometry_and_visible_text(
    authed_page: Page,
    ui_base_url,
    api_client,
    auth_token,
    source_id: int,
    minimum_type_counts: dict[str, int],
):
    source_before = get_presentation_json(api_client, auth_token, source_id)
    source_fingerprint = _presentation_fingerprint(source_before)
    duplicate_id = create_disposable_presentation(api_client, auth_token)
    try:
        prepared_copy = copy.deepcopy(source_before)
        slide_ids = [slide.get("id") for slide in prepared_copy.get("slides", [])]
        if slide_ids != list(range(1, len(slide_ids) + 1)):
            for normalized_id, slide in enumerate(prepared_copy["slides"], start=1):
                slide["id"] = normalized_id
                for item in slide.get("items", []):
                    item["slideId"] = normalized_id
        set_presentation_json(api_client, auth_token, duplicate_id, prepared_copy)
        duplicate_before = get_presentation_json(api_client, auth_token, duplicate_id)
        target_slide_id = next(
            int(slide["id"])
            for slide in duplicate_before.get("slides", [])
            if slide.get("id")
            and any(item.get("type") == "text" for item in slide.get("items", []))
        )
        counts = _item_type_counts(duplicate_before)
        for item_type, minimum in minimum_type_counts.items():
            assert counts.get(item_type, 0) >= minimum, (
                f"Fixture {source_id}: ожидали хотя бы {minimum} объектов {item_type}, "
                f"получили {counts.get(item_type, 0)}"
            )
        geometry_before = _item_geometry(duplicate_before)

        failures, console = _open_text_blocks_editor(authed_page, ui_base_url, duplicate_id)
        target_thumbnail = authed_page.locator(
            f'div[data-id="{target_slide_id}"][data-order]'
        ).first
        expect(target_thumbnail).to_be_attached(timeout=20_000)
        target_thumbnail.click()
        authed_page.wait_for_function(
            """(slideId) => Number(window.__SLIDER_QA__?.getTextAriaSnapshot?.().slideId)
                === Number(slideId)""",
            arg=target_slide_id,
            timeout=20_000,
        )
        text_objects = authed_page.locator('#editorLayer #item_parent[data-type="text"]')
        try:
            expect(text_objects.first).to_be_visible(timeout=30_000)
        except AssertionError as exc:
            diagnostic = {
                "sourceId": source_id,
                "failures": failures,
                "console": console,
                "body": authed_page.locator("body").inner_text()[:1000],
                "textSnapshot": _text_aria_snapshot(authed_page),
            }
            raise AssertionError(
                f"Fixture не отрисовала текстовые объекты: {diagnostic}"
            ) from exc
        visible_text = text_objects.all_inner_texts()
        assert visible_text, f"Fixture {source_id}: на первом слайде не найден видимый текст"
        rendered = "\n".join(visible_text).lower()
        assert "&nbsp;" not in rendered
        assert "<div" not in rendered
        assert "<br" not in rendered

        text_id = text_objects.first.get_attribute("data-id")
        assert text_id
        _focus_text_editor_for_typing(authed_page, text_id)
        authed_page.keyboard.insert_text("x")
        authed_page.keyboard.press("Backspace")
        _click_near_text_block_outside_selection(authed_page, text_id)
        _wait_for_snapshot_item_state(authed_page, text_id, editing=False)

        back = authed_page.locator("#editContent").locator(
            "xpath=preceding-sibling::div"
        ).get_by_role("button")
        with authed_page.expect_response(
            lambda response: response.url.split("?")[0].endswith("/api/rest_presentation")
            and response.request.method == "POST"
            and response.request.post_data_json.get("mode") == "set",
            timeout=30_000,
        ) as saved:
            back.click()
        assert saved.value.ok

        duplicate_after = get_presentation_json(api_client, auth_token, duplicate_id)
        _assert_item_geometry_stable(geometry_before, _item_geometry(duplicate_after))
        assert _presentation_fingerprint(
            get_presentation_json(api_client, auth_token, source_id)
        ) == source_fingerprint

        _open_text_blocks_editor(authed_page, ui_base_url, duplicate_id)
        authed_page.reload(wait_until="domcontentloaded")
        known_font_errors = [
            message
            for message in console
            if "[fonts-sync] failed to" in message and "font" in message.lower()
        ]
        if known_font_errors:
            allure.attach(
                "\n".join(known_font_errors),
                name="Известный внешний дефект пользовательских шрифтов 28746",
                attachment_type=allure.attachment_type.TEXT,
            )
        assert_editor_health(
            authed_page,
            failures,
            [message for message in console if message not in known_font_errors],
        )
    finally:
        delete_presentation(api_client, auth_token, duplicate_id)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-LOCAL-RECOVERY: локальная правка сохраняется после reload")
def test_editor_text_blocks_pending_local_edit_recovers_and_syncs(
    authed_page: Page, ui_base_url, editor_text_blocks_presentation, api_client, auth_token,
):
    """UI создаёт draft; IndexedDB только читается, а сохранение проверяется через API."""
    page = authed_page
    pid = editor_text_blocks_presentation
    _open_text_blocks_editor(page, ui_base_url, pid)
    text_id = _create_text_block(page, "Основной текст", "main")
    with page.expect_response(
        lambda response: response.url.split("?")[0].endswith("/api/rest_presentation")
        and response.request.method == "POST"
        and response.request.post_data_json.get("mode") == "set"
        and _tree_contains_text(response.request.post_data_json, "Серверный текст"),
        timeout=30_000,
    ) as initial_save:
        _type_and_save_text(page, text_id, "Серверный текст")
    assert initial_save.value.ok and initial_save.value.json().get("success") is True
    wait_for_presentation_json(
        page, api_client, auth_token, pid,
        lambda value: _tree_contains_text(value, "Серверный текст"),
        description="исходный текст сохранён на сервере", timeout_ms=60_000,
    )
    # Readback сервера не означает, что браузер уже завершил cleanIdb.
    page.wait_for_function("""async pid => {
        const db = await new Promise((resolve, reject) => {
            const request = indexedDB.open('keyval-store');
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
        });
        try {
            for (const name of db.objectStoreNames) {
                const value = await new Promise((resolve, reject) => {
                    const request = db.transaction(name).objectStore(name).get(String(pid));
                    request.onsuccess = () => resolve(request.result);
                    request.onerror = () => reject(request.error);
                });
                if (value != null) return false;
            }
            return true;
        } finally { db.close(); }
    }""", arg=pid, timeout=30_000)
    errors, messages = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: messages.append(message.text))

    # Не даём обычному autosave опередить проверку pending draft.
    # Это управляемая подготовка состояния, не oracle обработки HTTP 503.
    def hold_save(route):
        if route.request.method == "POST" and route.request.post_data_json.get("mode") == "set":
            route.fulfill(status=503, json={"success": False})
        else:
            route.continue_()

    marker = " Локальная правка после перезагрузки"
    page.route("**/api/rest_presentation", hold_save)
    try:
        _focus_text_editor_for_typing(page, text_id)
        page.keyboard.press("ControlOrMeta+End")
        page.keyboard.insert_text(marker)
        _click_near_text_block_outside_selection(page, text_id)
        page.wait_for_function("""async ([pid, marker]) => {
            const db = await new Promise((resolve, reject) => {
                const request = indexedDB.open('keyval-store');
                request.onsuccess = () => resolve(request.result);
                request.onerror = () => reject(request.error);
            });
            try {
                for (const name of db.objectStoreNames) {
                    const value = await new Promise((resolve, reject) => {
                        const request = db.transaction(name).objectStore(name).get(String(pid));
                        request.onsuccess = () => resolve(request.result);
                        request.onerror = () => reject(request.error);
                    });
                    if (JSON.stringify(value ?? null).includes(marker)) return true;
                }
                return false;
            } finally { db.close(); }
        }""", arg=[pid, marker], timeout=30_000)
        assert not _tree_contains_text(get_presentation_json(api_client, auth_token, pid), marker)

        messages.clear()
        with page.expect_response(
            lambda response: response.url.split("?")[0].endswith("/api/rest_presentation")
            and response.request.method == "POST"
            and response.request.post_data_json.get("mode") == "set"
            and _tree_contains_text(response.request.post_data_json, marker), timeout=30_000,
        ) as synced:
            # Старый документ больше не может отправить autosave; новый ещё
            # может загрузить draft и выполнить реальную синхронизацию IDB.
            page.reload(wait_until="commit")
            page.unroute("**/api/rest_presentation", hold_save)
    finally:
        page.unroute("**/api/rest_presentation", hold_save)
    assert synced.value.ok and synced.value.json().get("success") is True
    _wait_for_text_object_contains(page, text_id, marker.strip())
    assert any("sync IDB cache" in message for message in messages), "Не достигнут путь восстановления IDB"
    assert _tree_contains_text(get_presentation_json(api_client, auth_token, pid), marker)
    page.reload(wait_until="domcontentloaded")
    _wait_for_text_object_contains(page, text_id, marker.strip())
    assert not [error for error in errors if "circular" in error.lower()], errors


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-021b: legacy HTML hydrates and is saved as ProseMirror content")
def test_editor_text_blocks_legacy_html_value_migrates_on_edit_and_save(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "migration seed")
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda value: _tree_contains_text(value, "migration seed"),
        description="контрольный text item сохранён до подстановки legacy HTML",
        timeout_ms=60_000,
    )
    legacy_html = "<div>Legacy first</div><div><b>Legacy second</b></div>"
    _persisted_text_item(payload, text_id)["value"] = legacy_html
    set_presentation_json(api_client, auth_token, editor_text_blocks_presentation, payload)
    seeded = get_presentation_json(api_client, auth_token, editor_text_blocks_presentation)
    assert _persisted_text_item(seeded, text_id).get("value") == legacy_html

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_text_object_contains(authed_page, text_id, "Legacy first")
    _wait_for_text_object_contains(authed_page, text_id, "Legacy second")

    _focus_text_editor_for_typing(authed_page, text_id)
    authed_page.keyboard.press("ControlOrMeta+End")
    authed_page.keyboard.insert_text(" migrated")
    _wait_for_text_object_contains(authed_page, text_id, "migrated")
    _click_near_text_block_outside_selection(authed_page, text_id)
    _wait_for_editor_blur(authed_page, text_id)

    migrated = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda value: _tree_contains_text(_persisted_text_item(value, text_id).get("value"), "Legacy first")
        and _tree_contains_text(_persisted_text_item(value, text_id).get("value"), "Legacy second")
        and _tree_contains_text(_persisted_text_item(value, text_id).get("value"), "migrated"),
        description="отредактированный legacy HTML сохранён без потери текста",
        timeout_ms=60_000,
    )
    migrated_value = _persisted_text_item(migrated, text_id)["value"]
    assert isinstance(migrated_value, list), (
        "После редактирования legacy HTML должен сохраняться как массив ProseMirror-узлов, "
        f"actual_type={type(migrated_value).__name__}, actual={migrated_value!r}"
    )
    assert migrated_value
    assert all(isinstance(node, dict) and node.get("type") for node in migrated_value)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-021c: legacy doc.content string is repaired and persisted as nodes")
def test_editor_text_blocks_legacy_doc_string_content_is_repaired(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    new_context,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "legacy doc seed")
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda value: _tree_contains_text(value, "legacy doc seed"),
        description="контрольный text item сохранён до подстановки строкового content",
        timeout_ms=60_000,
    )
    broken_text = "Legacy template string content"
    _persisted_text_item(payload, text_id)["value"] = {
        "type": "doc",
        "attrs": {"textType": "main"},
        "content": broken_text,
    }
    authed_page.goto("about:blank")
    set_presentation_json(api_client, auth_token, editor_text_blocks_presentation, payload)
    prepared = get_presentation_json(
        api_client,
        auth_token,
        editor_text_blocks_presentation,
    )
    assert _persisted_text_item(prepared, text_id)["value"]["content"] == broken_text
    # Навигация не очищает IndexedDB: при совпадении device Editor предпочитает
    # локальную копию. Переносим только авторизацию, не локальный draft.
    authed_page = new_context(storage_state=authed_page.context.storage_state()).new_page()
    with authed_page.expect_response(
        lambda response: response.url.split("?")[0].endswith("/api/rest_presentation")
        and response.request.method == "POST"
        and response.request.post_data_json.get("mode") == "get",
    ) as loaded:
        failures, console = _open_text_blocks_editor(
            authed_page, ui_base_url, editor_text_blocks_presentation,
        )
    loaded_payload = loaded.value.json()["api"]
    if isinstance(loaded_payload, str):
        loaded_payload = json.loads(loaded_payload)
    assert _persisted_text_item(loaded_payload, text_id)["value"] == _persisted_text_item(prepared, text_id)["value"], (
        "TEST_DATA_ISSUE: Editor получил не тот legacy payload, который подготовлен через API"
    )
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_text_object_contains(authed_page, text_id, broken_text)
    _replace_and_save_text(authed_page, text_id, f"{broken_text} repaired")

    repaired = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda value: _contains_text_item_id(value, text_id)
        and _tree_contains_text(_persisted_text_item(value, text_id).get("value"), "repaired"),
        description="строковый doc.content восстановлен и сохранён",
        timeout_ms=60_000,
    )
    repaired_value = _persisted_text_item(repaired, text_id)["value"]
    assert isinstance(repaired_value, list), repaired_value
    assert all(isinstance(node, dict) and node.get("type") for node in repaired_value)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-021d: hardBreak in a generated list does not crash list conversion")
def test_editor_text_blocks_hard_break_list_switch_is_safe(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, "Маркированый список", "list_bullet")
    _type_and_save_text(authed_page, text_id, "Generated first")
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda value: _tree_contains_text(value, "Generated first"),
        description="контрольный список сохранён до подстановки hardBreak",
        timeout_ms=60_000,
    )
    persisted = _persisted_text_item(payload, text_id)
    list_item = _first_document_node(persisted.get("value"), "flatListItemUnordered")
    list_item["content"] = [
        {"type": "text", "text": "Generated first"},
        {"type": "hardBreak"},
        {"type": "text", "text": "Generated second"},
    ]
    set_presentation_json(api_client, auth_token, editor_text_blocks_presentation, payload)

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_text_object_contains(authed_page, text_id, "Generated first")
    _wait_for_text_object_contains(authed_page, text_id, "Generated second")
    _focus_text_editor_for_typing(authed_page, text_id)
    authed_page.keyboard.press("ControlOrMeta+A")
    _click_toolbar_button(authed_page, "Toggle ordered list")
    expect(_text_editor(authed_page, text_id).locator("ol")).to_be_visible(timeout=10_000)
    item = _snapshot_item(authed_page, text_id)
    assert _toolbar_button(item, "Toggle ordered list").get("pressed") is True
    _click_near_text_block_outside_selection(authed_page, text_id)
    _wait_for_editor_blur(authed_page, text_id)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda value: _tree_contains_text(value, "Generated first")
        and _tree_contains_text(value, "Generated second"),
        description="список с hardBreak сохранён после безопасного переключения",
        timeout_ms=60_000,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-021e: side-panel color synchronizes item, text and list marker")
@pytest.mark.parametrize(
    ("label", "expected_type"),
    (
        pytest.param("Основной текст", "main", id="main"),
        pytest.param("Маркированый список", "list_bullet", id="bullet-list"),
    ),
)
def test_editor_text_blocks_side_panel_color_is_live_and_persistent(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    _type_and_save_text(authed_page, text_id, "Side panel color")
    _click_locator_near_top_left(authed_page, _text_object(authed_page, text_id))
    _wait_for_snapshot_item_state(authed_page, text_id, selected=True)
    _open_selected_item_side_menu(authed_page)
    color_input = authed_page.locator('input[class*="color_option_hex"]:visible').first
    color_input.fill("1A2B3C")
    expect(color_input).to_have_value("1A2B3C")

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda value: _contains_text_item_id(value, text_id)
        and str(_persisted_text_item(value, text_id).get("color", "")).upper() == "#1A2B3C",
        description=f"цвет {expected_type} из правой панели сохранён в item.color",
        timeout_ms=60_000,
    )
    assert _tree_contains_text(_persisted_text_item(persisted, text_id).get("value"), "Side panel color")
    rendered = authed_page.evaluate(
        """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            const leaf = host?.querySelector('span, p, h1, li');
            const listItem = host?.querySelector('li[aria-level]');
            return {
                textColor: leaf ? getComputedStyle(leaf).color : null,
                markerColor: listItem ? getComputedStyle(listItem, '::marker').color : null,
            };
        }""",
        text_id,
    )
    assert rendered["textColor"] == "rgb(26, 43, 60)", rendered
    if expected_type == "list_bullet":
        assert rendered["markerColor"] == "rgb(26, 43, 60)", rendered

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_text_object_contains(authed_page, text_id, "Side panel color")
    _click_locator_near_top_left(authed_page, _text_object(authed_page, text_id))
    _open_selected_item_side_menu(authed_page)
    expect(authed_page.locator('input[class*="color_option_hex"]:visible').first).to_have_value("1A2B3C")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-021f: edited template text survives save and reload")
def test_editor_text_blocks_template_text_survives_edit_save_and_reload(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    _add_visible_template_with_text(authed_page)
    authed_page.wait_for_function(
        "() => (window.__SLIDER_QA__?.getTextAriaSnapshot?.().items?.length ?? 0) > 0",
        timeout=20_000,
    )
    template_snapshot = _text_aria_snapshot(authed_page)
    slide_id = int(template_snapshot["slideId"])
    template_items = template_snapshot["items"]
    assert template_items, template_snapshot
    text_id = str(template_items[0]["id"])
    persisted_text = "Template text persists 24182"

    parent = _text_object(authed_page, text_id)
    expect(parent).to_be_visible(timeout=10_000)
    _click_locator_near_top_left(authed_page, parent)
    _focus_text_editor_for_typing(authed_page, text_id)
    authed_page.keyboard.insert_text(persisted_text)
    _wait_for_text_object_contains(authed_page, text_id, persisted_text)
    _click_near_text_block_outside_selection(authed_page, text_id)
    _wait_for_editor_blur(authed_page, text_id)

    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda value: _contains_text_item_id(value, text_id)
        and _tree_contains_text(_persisted_text_item(value, text_id).get("value"), persisted_text),
        description="отредактированный template text сохранён",
        timeout_ms=60_000,
    )
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _activate_slide_by_id(authed_page, slide_id)
    _wait_for_text_object_contains(authed_page, text_id, persisted_text)
    reloaded = get_presentation_json(api_client, auth_token, presentation_id)
    assert _tree_contains_text(_persisted_text_item(reloaded, text_id).get("value"), persisted_text)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-021g: all template text modes render and persist their source contract")
def test_editor_text_blocks_template_modes_render_and_persist_source_contract(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    prepared: list[tuple[str, str, str]] = []
    for mode, expected_text in (
        ("lorem", "Generated lorem placeholder"),
        ("temp_original", "Template original placeholder"),
        ("original", "Original visible value"),
    ):
        text_id = _create_text_block(authed_page, "Основной текст", "main")
        seed = f"seed-{mode}"
        _type_and_save_text(authed_page, text_id, seed)
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            presentation_id,
            lambda current, current_id=text_id, current_seed=seed: (
                _contains_text_item_id(current, current_id)
                and _tree_contains_text(
                    _persisted_text_item(current, current_id).get("value"),
                    current_seed,
                )
            ),
            description=f"seed для template-mode {mode} сохранён",
        )
        prepared.append((text_id, mode, expected_text))

    payload = get_presentation_json(api_client, auth_token, presentation_id)
    for index, (text_id, mode, expected_text) in enumerate(prepared):
        item = _persisted_text_item(payload, text_id)
        doc = {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": expected_text}],
                }
            ],
        }
        item.update(
            {
                "isTemp": True,
                "oldId": int(text_id),
                "isTextToLorem": mode,
                "top": 120 + index * 220,
                "height": 120,
            }
        )
        if mode == "original":
            item["value"] = doc
            item["placeholder"] = {
                "type": "doc",
                "content": [{"type": "paragraph"}],
            }
            item["isGeneratedLorem"] = False
        else:
            item["value"] = {
                "type": "doc",
                "content": [{"type": "paragraph"}],
            }
            item["placeholder"] = doc
            item["isGeneratedLorem"] = mode == "lorem"
    set_presentation_json(api_client, auth_token, presentation_id, payload)

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    for text_id, mode, expected_text in prepared:
        editor = _text_editor(authed_page, text_id)
        if mode == "original":
            expect(editor).to_contain_text(expected_text, timeout=10_000)
        else:
            expect(editor).to_have_attribute("aria-placeholder", expected_text, timeout=10_000)
            expect(editor).to_have_text("")
        box = _text_object(authed_page, text_id).bounding_box()
        assert box and box["height"] > 0, f"{mode}: template text не имеет видимой высоты"

    persisted = get_presentation_json(api_client, auth_token, presentation_id)
    for text_id, mode, expected_text in prepared:
        item = _persisted_text_item(persisted, text_id)
        assert item["isTextToLorem"] == mode
        assert item["isTemp"] is True
        if mode == "original":
            assert _document_text(item["value"]) == expected_text
            assert not _document_text(item["placeholder"])
        else:
            assert not _document_text(item["value"])
            assert _document_text(item["placeholder"]) == expected_text

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    for text_id, mode, expected_text in prepared:
        editor = _text_editor(authed_page, text_id)
        if mode == "original":
            expect(editor).to_contain_text(expected_text, timeout=10_000)
        else:
            expect(editor).to_have_attribute("aria-placeholder", expected_text, timeout=10_000)
            expect(editor).to_have_text("")
        box = _text_object(authed_page, text_id).bounding_box()
        assert box and box["height"] > 0, f"{mode}: template text схлопнулся после reload"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-021h: global font update preserves template dashed outline")
def test_editor_text_blocks_global_font_update_preserves_template_dashed_outline(
    request,
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Template border seed")
    before_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id)
        and _tree_contains_text(_persisted_text_item(payload, text_id), "Template border seed"),
        description="текст seed сохранён до подготовки template outline",
    )
    item = next(
        item
        for slide in before_payload["slides"]
        for item in slide["items"]
        if str(item.get("id")) == str(text_id)
    )
    item.update(
        {
            "isTemp": True,
            "oldId": int(text_id),
            "isTextToLorem": "temp_original",
            "value": {"type": "doc", "content": [{"type": "paragraph"}]},
            "placeholder": {
                "type": "doc",
                "content": [
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": "Template placeholder"}],
                    }
                ],
            },
        }
    )
    before_font = copy.deepcopy(before_payload.get("fonts", {}).get("main", {}))
    auth_state = authed_page.context.storage_state()
    browser = authed_page.context.browser
    assert browser is not None
    authed_page.goto("about:blank")
    set_presentation_json(api_client, auth_token, presentation_id, before_payload)
    prepared = get_presentation_json(api_client, auth_token, presentation_id)
    prepared_item = next(i for s in prepared["slides"] for i in s["items"] if str(i.get("id")) == str(text_id))
    assert prepared_item.get("isTemp") is True and prepared_item.get("isTextToLorem") == "temp_original", {
        key: prepared_item.get(key) for key in ("id", "isTemp", "isTextToLorem", "oldId")
    }
    fresh_context = browser.new_context(storage_state=auth_state)
    request.addfinalizer(fresh_context.close)
    authed_page = fresh_context.new_page()
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    _wait_for_text_blocks_editor_ready(authed_page)
    expect(_text_editor(authed_page, text_id)).to_be_visible(timeout=10_000)
    border = _template_text_border_state(authed_page, text_id)
    assert border["found"] and border["style"] == "dashed", border

    settings = authed_page.locator('[data-modal-type="settings"]')
    expect(settings).to_have_count(1)
    settings.click(trial=True)
    settings.click()
    _open_style_settings(authed_page)
    settings_page = authed_page.locator(".setting-page")
    expect(settings_page).to_be_visible(timeout=10_000)
    settings_page.get_by_text("Вид основного текста:", exact=True).click()

    font_size = settings_page.locator('input[type="number"]:visible')
    expect(font_size).to_have_count(1)
    current_size = float(font_size.input_value())
    font_size.fill(str(int(current_size + 1)))
    font_size.press("Enter")
    settings_page.get_by_role("button", name="Сохранить", exact=True).click()
    settings_page.get_by_role("button", name="Назад", exact=True).click()
    expect(settings_page).to_be_hidden(timeout=10_000)

    saved_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: (
            payload.get("fonts", {}).get("main", {}) != before_font
            and _contains_text_item_id(payload, text_id)
            and _persisted_text_item(payload, text_id).get("isTemp") is True
            and bool(_persisted_text_item(payload, text_id).get("oldId"))
            and _persisted_text_item(payload, text_id).get("isTextToLorem")
            == "temp_original"
        ),
        description="global font style main изменён и сохранён",
    )
    saved_item = _persisted_text_item(saved_payload, text_id)
    assert saved_item["isTemp"] is True
    assert saved_item["isTextToLorem"] == "temp_original"
    border = _template_text_border_state(authed_page, text_id)
    assert border["found"] and border["style"] == "dashed", border

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    reloaded_item = _persisted_text_item(
        get_presentation_json(api_client, auth_token, presentation_id),
        text_id,
    )
    assert reloaded_item["isTemp"] is True, reloaded_item
    assert reloaded_item["isTextToLorem"] == "temp_original", reloaded_item
    expect(_text_editor(authed_page, text_id)).to_be_visible(timeout=10_000)
    border = _template_text_border_state(authed_page, text_id)
    assert border["found"] and border["style"] == "dashed", border
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-022: marker follows the first character font size across indentation")
@pytest.mark.parametrize(("label", "expected_type"), LIST_SHIFT_TAB_BLOCK_TYPES)
def test_editor_text_blocks_marker_font_size_tracks_text_and_survives_indent(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    authed_page.keyboard.type("Marker size")
    before = _first_list_marker_style(authed_page, text_id)
    assert before and before["markerFontSize"] == before["textFontSize"], before

    increment = authed_page.get_by_role("button", name="Increment value")
    expect(increment).to_be_visible(timeout=10_000)
    increment.click()
    authed_page.wait_for_function(
        """([textId, previous]) => {
            const li = document.querySelector(`#editorLayer [data-text-id="${textId}"] li[aria-level]`);
            return Boolean(li && getComputedStyle(li, '::marker').fontSize !== previous);
        }""",
        arg=[text_id, before["markerFontSize"]],
        timeout=10_000,
    )
    increased = _first_list_marker_style(authed_page, text_id)
    assert increased["markerFontSize"] == increased["textFontSize"], increased

    decrement = authed_page.get_by_role("button", name="Decrement value")
    expect(decrement).to_be_visible(timeout=10_000)
    decrement.click()
    authed_page.wait_for_function(
        """([textId, previous]) => {
            const li = document.querySelector(`#editorLayer [data-text-id="${textId}"] li[aria-level]`);
            return Boolean(li && getComputedStyle(li, '::marker').fontSize !== previous);
        }""",
        arg=[text_id, increased["markerFontSize"]],
        timeout=10_000,
    )
    decreased = _first_list_marker_style(authed_page, text_id)
    assert decreased["markerFontSize"] == decreased["textFontSize"], decreased

    font_size_input = authed_page.get_by_role("menuitem", name="Set font size").locator("input")
    expect(font_size_input).to_be_visible(timeout=10_000)
    font_size_input.fill("36")
    font_size_input.press("Enter")
    authed_page.wait_for_function(
        """([textId, previous]) => {
            const li = document.querySelector(`#editorLayer [data-text-id="${textId}"] li[aria-level]`);
            return Boolean(li && getComputedStyle(li, '::marker').fontSize !== previous);
        }""",
        arg=[text_id, decreased["markerFontSize"]],
        timeout=10_000,
    )
    entered = _first_list_marker_style(authed_page, text_id)
    assert entered["markerFontSize"] == entered["textFontSize"], entered

    _click_toolbar_button(authed_page, "Indent list")
    _wait_for_list_indent_values(authed_page, text_id, [1])
    indented = _first_list_marker_style(authed_page, text_id)
    assert indented["markerFontSize"] == entered["markerFontSize"]
    assert indented["textFontSize"] == entered["textFontSize"]
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-023: Shift+Enter keeps one list item and Enter inherits its level")
@pytest.mark.parametrize(("label", "expected_type"), LIST_SHIFT_TAB_BLOCK_TYPES)
def test_editor_text_blocks_soft_break_and_enter_preserve_list_semantics(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    assert _snapshot_item(authed_page, text_id)["editing"] is True
    authed_page.keyboard.type("First line")
    authed_page.keyboard.press("Shift+Enter")
    authed_page.keyboard.type("Second line")
    _wait_for_list_indent_values(authed_page, text_id, [0])

    authed_page.keyboard.press("Enter")
    authed_page.keyboard.type("Next item")
    _wait_for_list_indent_values(authed_page, text_id, [0, 0])
    text = _text_object(authed_page, text_id).inner_text()
    assert all(value in text for value in ("First line", "Second line", "Next item")), text
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-024: Shift+Tab at L1 converts the item to plain text")
@pytest.mark.parametrize(("label", "expected_type"), LIST_SHIFT_TAB_BLOCK_TYPES)
def test_editor_text_blocks_shift_tab_at_l1_removes_list_marker(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    label,
    expected_type,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, label, expected_type)
    authed_page.keyboard.type("Plain after list")
    _wait_for_list_indent_values(authed_page, text_id, [0])
    assert _snapshot_item(authed_page, text_id)["editing"] is True

    authed_page.keyboard.press("Shift+Tab")
    authed_page.wait_for_function(
        """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            return Boolean(host
                && host.querySelectorAll('li[aria-level]').length === 0
                && host.textContent?.includes('Plain after list'));
        }""",
        arg=text_id,
        timeout=10_000,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-025: removing a saved link destroys its popover and keeps text")
def test_editor_text_blocks_remove_link_destroys_popover_and_keeps_text(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, "Основной текст", "main")
    text_value = "removable link"
    authed_page.keyboard.type(text_value)
    _text_editor(authed_page, text_id).select_text()
    _click_toolbar_button(authed_page, "Toggle link")

    form = authed_page.get_by_role("form", name="Link form")
    form.get_by_role("textbox", name="Link input").fill("https://example.com/remove-link")
    submitted = authed_page.evaluate(
        """() => {
            const linkForm = document.querySelector('[role="form"][aria-label="Link form"]');
            if (!linkForm) return false;
            linkForm.requestSubmit();
            return true;
        }"""
    )
    assert submitted
    _wait_for_text_link_href(authed_page, text_id, "example.com/remove-link")

    anchor = _text_editor(authed_page, text_id).locator('a[href*="example.com/remove-link"]')
    anchor.hover()
    expect(form).to_be_visible(timeout=10_000)
    remove_link = form.get_by_role("button", name="Remove link")
    expect(remove_link).to_be_visible(timeout=10_000)
    remove_link.click()

    expect(anchor).to_have_count(0, timeout=10_000)
    expect(form).to_be_hidden(timeout=10_000)
    _wait_for_text_object_contains(authed_page, text_id, text_value)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-025a: empty original template text is hidden on the board")
def test_editor_text_blocks_empty_original_template_text_is_hidden_on_board(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    new_context,
):
    presentation_id = editor_text_blocks_presentation
    _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "original seed")
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda value: _tree_contains_text(value, "original seed"),
        description="seed пустого original-блока сохранён",
    )
    item = _persisted_text_item(payload, text_id)
    item.update(
        {
            "isTemp": True,
            "oldId": int(text_id),
            "isTextToLorem": "original",
            "value": {"type": "doc", "attrs": {"textType": "main"}, "content": []},
            "placeholder": {
                "type": "doc",
                "attrs": {"textType": "main"},
                "content": [
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": "Введите текст"}],
                    }
                ],
            },
        }
    )
    authed_page.goto("about:blank")
    set_presentation_json(api_client, auth_token, presentation_id, payload)

    page = new_context(storage_state=authed_page.context.storage_state()).new_page()
    failures, console = _open_text_blocks_editor(page, ui_base_url, presentation_id)
    assert _empty_original_template_text_ids(get_presentation_json(api_client, auth_token, presentation_id)) == [
        str(text_id)
    ]
    expect(_text_editor(page, text_id)).to_have_css("opacity", "0", timeout=10_000)
    expect(
        page.locator(f'#editorLayer #content-placeholder[data-id="{text_id}"]')
    ).to_be_hidden(timeout=10_000)
    page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(page)
    expect(_text_editor(page, text_id)).to_have_css("opacity", "0", timeout=10_000)
    assert_editor_health(page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-026: empty template text is not mounted in presentation preview")
def test_editor_text_blocks_empty_template_text_is_skipped_in_preview(
    authed_page: Page,
    ui_base_url,
    editor_empty_template_text_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_empty_template_text_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    empty_template_ids = _empty_template_text_ids(payload)
    assert empty_template_ids, (
        "Fixture не содержит пустых template-origin text элементов: "
        f"{_template_text_debug(payload)}"
    )

    authed_page.get_by_test_id("preview-button").click()
    preview_board = authed_page.locator("#parent #board")
    expect(preview_board).to_be_visible(timeout=10_000)
    for text_id in empty_template_ids:
        expect(
            preview_board.locator(
                f'[data-text-id="{text_id}"], #item_parent[data-id="{text_id}"][data-type="text"]'
            )
        ).to_have_count(0)

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-027: deleting a linked text block destroys the active link popover")
def test_editor_text_blocks_delete_linked_block_destroys_active_popover(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, editor_text_blocks_presentation)

    text_id = _create_text_block(authed_page, "Основной текст", "main")
    text_value = "linked block to delete"
    authed_page.keyboard.type(text_value)
    _text_editor(authed_page, text_id).select_text()
    _click_toolbar_button(authed_page, "Toggle link")
    form = authed_page.get_by_role("form", name="Link form")
    form.get_by_role("textbox", name="Link input").fill("https://example.com/delete-linked-block")
    assert authed_page.evaluate(
        """() => {
            const linkForm = document.querySelector('[role="form"][aria-label="Link form"]');
            if (!linkForm) return false;
            linkForm.requestSubmit();
            return true;
        }"""
    )
    _wait_for_text_link_href(authed_page, text_id, "example.com/delete-linked-block")
    _click_near_text_block_outside_selection(authed_page, text_id)
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda payload: _contains_text_item_id(payload, text_id)
        and _tree_contains_text(payload, text_value),
        description="linked text block сохранён до удаления",
        timeout_ms=60_000,
    )

    parent = _text_object(authed_page, text_id)
    parent.click(position={"x": 2, "y": 2})
    layer_menu = authed_page.get_by_role("menuitem", name="Layer menu", exact=True)
    layer_menu.click()
    authed_page.get_by_role("option", name="Показать слои", exact=True).click()
    layers = authed_page.locator('[class*="layersMenuWorkingArea"]:visible')
    layer_title = layers.locator('span[title="Текст 1"]')
    expect(layer_title).to_have_count(1, timeout=10_000)
    layer_title.locator("..").click()
    authed_page.wait_for_function(
        """(textId) => window.__SLIDER_QA__?.getTextAriaSnapshot?.().items
            .some((item) => String(item.id) === String(textId) && item.selected && !item.editing)""",
        arg=text_id,
        timeout=10_000,
    )
    anchor = _text_editor(authed_page, text_id).locator('a[href*="example.com/delete-linked-block"]')
    anchor.hover()
    expect(form).to_be_visible(timeout=10_000)

    authed_page.keyboard.press("Delete")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda payload: not _contains_text_item_id(payload, text_id),
        description="linked text block удалён",
        timeout_ms=60_000,
    )
    authed_page.wait_for_function(
        """(textId) => !window.__SLIDER_QA__?.getTextAriaSnapshot?.().items
            .some((item) => String(item.id) === String(textId))""",
        arg=text_id,
        timeout=10_000,
    )
    expect(parent).to_be_hidden(timeout=10_000)
    expect(form).to_be_hidden(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-028: PDF print document skips empty template text")
def test_editor_text_blocks_pdf_skips_empty_template_text(
    authed_page: Page,
    ui_base_url,
    editor_empty_template_text_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_empty_template_text_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    payload = get_presentation_json(api_client, auth_token, presentation_id)
    empty_ids = _empty_template_text_ids(payload)
    filled_ids = _filled_template_text_ids(payload)
    assert empty_ids and filled_ids

    _install_pdf_dom_capture(authed_page)
    _click_save_pdf(authed_page)
    authed_page.wait_for_function("() => window.__qaPdfPrintCalls > 0", timeout=45_000)
    captured = authed_page.evaluate("() => window.__qaPdfCapturedHtml")
    assert captured
    empty_item = _persisted_text_item(payload, empty_ids[0])
    empty_placeholder = _document_text(empty_item.get("placeholder")).strip()[:40]
    filled_samples = [
        _document_text(_persisted_text_item(payload, text_id).get("value")).strip()[:40]
        for text_id in filled_ids
    ]
    assert empty_placeholder, empty_item
    assert any(sample and sample in captured for sample in filled_samples), (
        "Print document не содержит контрольный заполненный template-text"
    )
    assert empty_placeholder not in captured, (
        f"Пустой template placeholder попал в PDF print document: {empty_placeholder!r}"
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-029: side-menu spacing controls expose requirement boundaries")
def test_editor_text_blocks_spacing_boundaries_are_applied_and_persisted(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Spacing boundaries")
    _click_locator_near_top_left(authed_page, _text_object(authed_page, text_id))
    _wait_for_snapshot_item_state(authed_page, text_id, selected=True)
    _open_selected_item_side_menu(authed_page)

    extra_options = authed_page.locator('div[class*="dropdown_header"]').filter(
        has_text="Дополнительные опции"
    )
    expect(extra_options).to_have_count(1)
    expect(extra_options).to_be_visible(timeout=10_000)
    expand_button = extra_options.get_by_role("button")
    expect(expand_button).to_have_count(1)
    expand_button.click(trial=True)
    expand_button.click()
    expect(authed_page.get_by_text("Межстрочный", exact=False)).to_be_visible(timeout=10_000)

    line_height = _visible_number_input_by_range(
        authed_page, minimum="0", maximum="9.99", step="0.01"
    )
    letter_spacing = _visible_number_input_by_range(
        authed_page, minimum="0", maximum="1000", step="1"
    )

    for control, field, value in (
        (line_height, "lineHeight", "0"),
        (line_height, "lineHeight", "9.99"),
        (letter_spacing, "letterSpacing", "0"),
        (letter_spacing, "letterSpacing", "1000"),
    ):
        control.fill(value)
        control.press("Enter")
        expect(control).to_have_value(value)
        expected = float(value)
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload, key=field, target=expected: _contains_text_item_id(payload, text_id)
            and abs(float(_persisted_text_item(payload, text_id).get(key, -1)) - target) < 0.001,
            description=f"{field} сохраняет граничное значение {value}",
            timeout_ms=60_000,
        )

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    persisted = _persisted_text_item(
        get_presentation_json(api_client, auth_token, presentation_id), text_id
    )
    assert persisted["lineHeight"] == pytest.approx(9.99)
    assert persisted["letterSpacing"] == pytest.approx(1000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-030: font-size input is limited to the requirement range 1..400")
@pytest.mark.xfail(
    strict=True,
    raises=FontSizeBoundaryDefect,
    reason="BUG-24182-FONT-SIZE-UPPER-BOUND: Editor accepts and persists 401 pt",
)
def test_editor_text_blocks_font_size_control_uses_requirement_range(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(
        authed_page, ui_base_url, presentation_id
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Font boundary")
    _click_locator_near_top_left(authed_page, _text_object(authed_page, text_id))
    _wait_for_snapshot_item_state(authed_page, text_id, selected=True)
    _open_selected_item_side_menu(authed_page)

    font_size = authed_page.get_by_role("menuitem", name="Set font size").locator("input")
    expect(font_size).to_have_count(1)
    expect(font_size).to_be_visible(timeout=10_000)
    actual_maximum = font_size.get_attribute("max")

    font_size.fill("400")
    font_size.press("Enter")
    expect(font_size).to_have_value("400")
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id)
        and float(_persisted_text_item(payload, text_id).get("fontSize", 0)) > 100,
        description="допустимая верхняя граница 400 pt сохранена",
        timeout_ms=60_000,
    )

    font_size.fill("401")
    font_size.press("Enter")
    displayed_value = float(font_size.input_value())
    if displayed_value <= 400:
        assert actual_maximum == "400", (
            f"Поле отклонило 401 pt, но публикует неожиданную верхнюю границу {actual_maximum}"
        )
        assert_editor_health(authed_page, failures, console)
        return

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id),
        description="недопустимый размер 401 pt сохранён",
        timeout_ms=60_000,
    )
    saved_font_size = float(_persisted_text_item(persisted, text_id)["fontSize"])

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _click_locator_near_top_left(authed_page, _text_object(authed_page, text_id))
    _open_selected_item_side_menu(authed_page)
    reloaded_font_size = authed_page.get_by_role("menuitem", name="Set font size").locator(
        "input"
    )
    expect(reloaded_font_size).to_have_count(1)
    reloaded_value = float(reloaded_font_size.input_value())
    assert_editor_health(authed_page, failures, console)
    raise FontSizeBoundaryDefect(
        "Editor принял значение выше требуемого max=400: "
        f"input={displayed_value}, item.fontSize={saved_font_size}, "
        f"after_reload={reloaded_value}, declared_max={actual_maximum}"
    )


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-031: inline shortcuts format only the selected text range")
def test_editor_text_blocks_inline_shortcuts_format_only_selection_and_persist(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Marked plain")
    _focus_text_editor_for_typing(authed_page, text_id)
    authed_page.keyboard.press("Home")
    for _ in "Marked":
        authed_page.keyboard.press("Shift+ArrowRight")
    for label in ("Жирный", "Курсив", "Подчеркивание"):
        _apply_selected_text_style(authed_page, label)
    _click_near_text_block_outside_selection(authed_page, text_id)
    _wait_for_editor_blur(authed_page, text_id)

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id)
        and {"bold", "italic", "underline"}.issubset(
            _text_leaf_marks(_persisted_text_item(payload, text_id).get("value"), "Marked")
        ),
        description="bold/italic/underline сохранены только для выбранного диапазона",
        timeout_ms=60_000,
    )
    value = _persisted_text_item(persisted, text_id)["value"]
    assert {"bold", "italic", "underline"}.issubset(_text_leaf_marks(value, "Marked"))
    assert not {"bold", "italic", "underline"}.intersection(
        _text_leaf_marks(value, " plain")
    )

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    reloaded_value = _persisted_text_item(
        get_presentation_json(api_client, auth_token, presentation_id), text_id
    )["value"]
    assert {"bold", "italic", "underline"}.issubset(
        _text_leaf_marks(reloaded_value, "Marked")
    )
    assert not {"bold", "italic", "underline"}.intersection(
        _text_leaf_marks(reloaded_value, " plain")
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-032: typing batches survive undo/redo of deleting all content")
def test_editor_text_blocks_deleted_typing_batches_follow_undo_redo_history(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(
        authed_page, ui_base_url, editor_text_blocks_presentation
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _wait_for_editor_focus(authed_page, text_id)
    authed_page.keyboard.insert_text("first batch")
    authed_page.wait_for_timeout(500)
    authed_page.keyboard.insert_text(" second batch")
    authed_page.wait_for_timeout(500)
    _wait_for_text_object_contains(authed_page, text_id, "first batch second batch")

    authed_page.keyboard.press("ControlOrMeta+A")
    authed_page.keyboard.press("Backspace")
    expect(_text_editor(authed_page, text_id)).to_have_text("")
    authed_page.keyboard.press("ControlOrMeta+Z")
    expect(_text_editor(authed_page, text_id)).to_have_text("first batch second batch")
    authed_page.keyboard.press("ControlOrMeta+Y")
    expect(_text_editor(authed_page, text_id)).to_have_text("")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-033: mixed font sizes increment per run and direct input unifies")
def test_editor_text_blocks_mixed_font_sizes_increment_and_unify(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "small large")

    mixed = None
    for expected_runs, (start, length, size) in enumerate(
        ((0, 5, "20"), (6, 5, "30")), start=1
    ):
        _select_text_range(authed_page, text_id, start=start, length=length)
        font_size = authed_page.get_by_role("menuitem", name="Set font size").locator("input")
        expect(font_size).to_be_visible(timeout=10_000)
        font_size.click(trial=True)
        font_size.click()
        font_size.fill(size)
        font_size.press("Enter")
        authed_page.wait_for_timeout(600)
        _click_near_text_block_outside_selection(authed_page, text_id)
        mixed = wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload, count=expected_runs: _contains_text_item_id(payload, text_id)
            and len({
                persisted_size
                for _, persisted_size in _document_text_style_sizes(
                    _persisted_text_item(payload, text_id).get("value")
                )
                if persisted_size
            }) >= count,
            description=f"после диапазона {expected_runs} сохранено {expected_runs} font-size runs",
            timeout_ms=60_000,
        )

    assert mixed is not None
    mixed_sizes = _document_text_style_sizes(_persisted_text_item(mixed, text_id)["value"])
    assert len({size for _, size in mixed_sizes if size}) >= 2, (
        f"Два выбранных диапазона должны сохранить разные размеры: {mixed_sizes}"
    )
    mixed_values = sorted(float(size.removesuffix("px")) for _, size in mixed_sizes if size)

    _select_text_range(authed_page, text_id, start=0, length=11)
    mixed_font_size_input = authed_page.get_by_role("menuitem", name="Set font size").locator(
        "input"
    )
    expect(mixed_font_size_input).to_have_value("20")
    increment = authed_page.get_by_role("button", name="Increment value")
    expect(increment).to_be_visible(timeout=10_000)
    increment.click(trial=True)
    increment.click()
    expect(mixed_font_size_input).to_have_value("21")
    _click_near_text_block_outside_selection(authed_page, text_id)
    incremented = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id)
        and sorted(
            float(size.removesuffix("px"))
            for _, size in _document_text_style_sizes(
                _persisted_text_item(payload, text_id).get("value")
            )
            if size
        ) == pytest.approx([value + 2 for value in mixed_values]),
        description="каждый mixed run увеличен на один UI-пункт",
        timeout_ms=60_000,
    )
    incremented_sizes = _document_text_style_sizes(
        _persisted_text_item(incremented, text_id)["value"]
    )
    incremented_values = sorted(
        float(size.removesuffix("px")) for _, size in incremented_sizes if size
    )
    assert incremented_values == pytest.approx([value + 2 for value in mixed_values]), (
        f"Increment должен увеличить каждый run на 1 UI pt (2 persisted px): "
        f"{mixed_sizes} -> {incremented_sizes}"
    )

    _select_text_range(authed_page, text_id, start=0, length=11)
    font_size = authed_page.get_by_role("menuitem", name="Set font size").locator("input")
    font_size.click(trial=True)
    font_size.click()
    font_size.fill("24")
    font_size.press("Enter")
    _click_near_text_block_outside_selection(authed_page, text_id)
    unified = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id)
        and {
            size
            for _, size in _document_text_style_sizes(
                _persisted_text_item(payload, text_id).get("value")
            )
            if size
        } and len({
            size
            for _, size in _document_text_style_sizes(
                _persisted_text_item(payload, text_id).get("value")
            )
            if size
        }) == 1,
        description="direct font-size input унифицировал все mixed runs",
        timeout_ms=60_000,
    )
    unified_sizes = {
        size
        for _, size in _document_text_style_sizes(_persisted_text_item(unified, text_id)["value"])
        if size
    }
    assert len(unified_sizes) == 1, unified_sizes
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-034: ordered-list custom start hydrates and survives editing")
@pytest.mark.xfail(
    strict=True,
    raises=CustomOrderedStartDefect,
    reason="BUG-24182-CUSTOM-ORDERED-START-EDIT: custom counters reset on focus",
)
def test_editor_text_blocks_ordered_list_custom_start_persists(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Нумерованый список", "list_number")
    authed_page.keyboard.type("Fifth")
    authed_page.keyboard.press("Enter")
    authed_page.keyboard.type("Sixth")
    _click_near_text_block_outside_selection(authed_page, text_id)
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda value: _contains_text_item_id(value, text_id)
        and all(_tree_contains_text(value, text) for text in ("Fifth", "Sixth")),
        description="ordered list сохранён до custom-start fixture",
        timeout_ms=60_000,
    )
    ordered_items = [
        node
        for node in _persisted_text_item(payload, text_id)["value"]
        if isinstance(node, dict) and node.get("type") == "flatListItemOrdered"
    ]
    assert len(ordered_items) == 2, ordered_items
    ordered_items[0].setdefault("attrs", {})["counter"] = 5
    ordered_items[1].setdefault("attrs", {})["counter"] = 6
    set_presentation_json(api_client, auth_token, presentation_id, payload)

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    ordered_editor = _text_editor(authed_page, text_id)
    expect(ordered_editor.locator('ol[start="5"]')).to_contain_text("Fifth")
    expect(ordered_editor.locator('ol[start="6"]')).to_contain_text("Sixth")

    _focus_text_editor_for_typing(authed_page, text_id)
    authed_page.wait_for_timeout(500)
    starts_after_focus = ordered_editor.locator("ol").evaluate_all(
        "lists => lists.map(list => list.getAttribute('start'))"
    )
    if "6" not in starts_after_focus:
        raise CustomOrderedStartDefect(
            f"Custom counters 5/6 потеряны после входа в editing: {starts_after_focus}"
        )
    sixth_item = ordered_editor.locator('ol[start="6"] li')
    expect(sixth_item).to_be_visible(timeout=10_000)
    sixth_item.click()
    authed_page.keyboard.press("End")
    authed_page.keyboard.insert_text(" persisted")
    _click_near_text_block_outside_selection(authed_page, text_id)
    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda value: _contains_text_item_id(value, text_id)
        and _tree_contains_text(value, "Sixth persisted"),
        description="custom-start ordered list отредактирован и сохранён",
        timeout_ms=60_000,
    )
    saved_counters = [
        node.get("attrs", {}).get("counter")
        for node in _persisted_text_item(saved, text_id)["value"]
        if isinstance(node, dict) and node.get("type") == "flatListItemOrdered"
    ]
    assert saved_counters == [5, 6]
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-035: list alignment supports left, center and right")
def test_editor_text_blocks_list_alignment_matrix_is_live_and_persistent(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Маркированый список", "list_bullet")
    _type_and_save_text(authed_page, text_id, "Aligned list")
    _focus_text_editor_for_typing(authed_page, text_id)

    for label, expected_align in (
        ("По центру", "center"),
        ("По правому краю", "right"),
        ("По левому краю", "left"),
    ):
        _click_toolbar_button(authed_page, "Toggle text align")
        option = authed_page.get_by_role("menuitemradio", name=label, exact=True)
        expect(option).to_be_visible(timeout=10_000)
        option.click(trial=True)
        option.click()
        authed_page.wait_for_function(
            """([textId, alignment]) => {
                const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
                const list = host?.querySelector('ul, ol');
                return Boolean(list && getComputedStyle(list).textAlign === alignment);
            }""",
            arg=[text_id, expected_align],
            timeout=10_000,
        )
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload, alignment=expected_align: _contains_text_item_id(payload, text_id)
            and _persisted_text_item(payload, text_id).get("textAlign") == alignment,
            description=f"list textAlign={expected_align} сохранён",
            timeout_ms=60_000,
        )

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    persisted = _persisted_text_item(
        get_presentation_json(api_client, auth_token, presentation_id), text_id
    )
    assert persisted.get("textAlign") == "left"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-036: inline color changes only the selected text range")
def test_editor_text_blocks_inline_color_is_scoped_and_persistent(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Color plain")
    _select_text_range(authed_page, text_id, start=0, length=5)
    _click_toolbar_button(authed_page, "Toggle color")
    accent = authed_page.get_by_role("radio", name="Select color accent1")
    expect(accent).to_be_visible(timeout=10_000)
    accent.click(trial=True)
    accent.click()
    _click_near_text_block_outside_selection(authed_page, text_id)

    expected_color = str(
        get_presentation_json(api_client, auth_token, presentation_id)["colors"]["accent1"]
    ).upper()

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id)
        and _matches_theme_color(
            _text_leaf_mark_attrs(
                _persisted_text_item(payload, text_id).get("value"), "Color", "textStyle"
            ).get("color"),
            "accent1",
            expected_color,
        ),
        description="inline color сохранён на выбранном leaf",
        timeout_ms=60_000,
    )
    value = _persisted_text_item(persisted, text_id)["value"]
    assert _matches_theme_color(
        _text_leaf_mark_attrs(value, "Color", "textStyle").get("color"),
        "accent1",
        expected_color,
    )
    assert not _matches_theme_color(
        _text_leaf_mark_attrs(value, " plain", "textStyle").get("color"),
        "accent1",
        expected_color,
    )

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    reloaded = _persisted_text_item(
        get_presentation_json(api_client, auth_token, presentation_id), text_id
    )["value"]
    assert _matches_theme_color(
        _text_leaf_mark_attrs(reloaded, "Color", "textStyle").get("color"),
        "accent1",
        expected_color,
    )
    assert not _matches_theme_color(
        _text_leaf_mark_attrs(reloaded, " plain", "textStyle").get("color"),
        "accent1",
        expected_color,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("ATOM-STYLE-06: списки сохраняют структуру и получают локальные scoped стили")
def test_editor_text_blocks_atomic_list_scope_preserves_list_structure_and_scoped_styles(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)

    source_id = _create_text_block(authed_page, "Маркированый список", "list_bullet")
    _type_and_save_text(authed_page, source_id, "Source list")
    _select_text_range(authed_page, source_id, start=0, length=6)
    _apply_selected_text_style(authed_page, "Жирный")
    _click_toolbar_button(authed_page, "Toggle color")
    accent2 = authed_page.get_by_role("radio", name="Select color accent2")
    expect(accent2).to_be_visible(timeout=10_000)
    accent2.click()

    _copy_text_style(authed_page)

    target_id = _create_text_block(authed_page, "Маркированый список", "list_bullet")
    _type_and_save_text(authed_page, target_id, "Target list")
    _select_text_range(authed_page, target_id, start=0, length=6)
    _paste_text_style(authed_page)

    authed_page.wait_for_function(
        "() => Boolean(document.querySelector(`#editorLayer [data-text-id='" + target_id + "'] ul`))",
        timeout=10_000,
    )

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, target_id),
        description="локальные scoped стили должны примениться только к выделенной части списка",
        timeout_ms=60_000,
    )

    target_editor = _text_editor(authed_page, target_id)
    expect(target_editor.locator("ul")).to_be_visible(timeout=10_000)
    expect(target_editor.locator("li")).to_have_count(1, timeout=10_000)

    info = _text_range_mark_info(_persisted_text_item(persisted, target_id).get("value"))
    if len(info) < len("Target list") or not all("bold" in marks and "textStyle" in marks for marks, _ in info[:6]):
        raise FormatPainterNoopDefect(f"Target list range did not receive style: {info}")
    assert all("bold" not in marks and "textStyle" not in marks for marks, _ in info[6:]), info
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("ATOM-STYLE-07: смешанная стилизация сохраняется после reload")
@pytest.mark.xfail(
    strict=True,
    reason="BUG-24182-FORMAT-PAINTER-APPLY-NOOP: shortcut does not apply scoped style",
    raises=FormatPainterNoopDefect,
)
def test_editor_text_blocks_atomic_style_scope_persists_after_reload(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)

    source_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, source_id, "Persisted style")
    _select_text_range(authed_page, source_id, start=0, length=8)
    _apply_selected_text_style(authed_page, "Жирный")
    _click_toolbar_button(authed_page, "Toggle color")
    accent1 = authed_page.get_by_role("radio", name="Select color accent1")
    expect(accent1).to_be_visible(timeout=10_000)
    accent1.click()

    _copy_text_style(authed_page)

    target_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, target_id, "Persist target")
    _focus_text_editor_for_typing(authed_page, target_id)
    _select_text_range(authed_page, target_id, start=0, length=7)
    _paste_text_style(authed_page)

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, target_id),
        description="слои bold/textStyle применились только к целевой области до reload",
        timeout_ms=60_000,
    )

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    reloaded = _persisted_text_item(
        get_presentation_json(api_client, auth_token, presentation_id),
        target_id,
    )["value"]
    info = _text_range_mark_info(reloaded)
    if len(info) < len("Persist target") or not all("bold" in marks and "textStyle" in marks for marks, _ in info[:7]):
        raise FormatPainterNoopDefect(f"Persisted target range did not receive style: {info}")
    assert all("bold" not in marks and "textStyle" not in marks for marks, _ in info[7:]), info
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("ATOM-STYLE-08: paste без активного target-диапазона не меняет стиль")
def test_editor_text_blocks_atomic_noop_when_target_selection_is_caret_only(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)

    source_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, source_id, "Noop source")
    _select_text_range(authed_page, source_id, start=0, length=4)
    _copy_text_style(authed_page)

    target_id = _create_text_block(authed_page, "Основной текст", "main")
    target_value = "Noop target"
    _type_and_save_text(authed_page, target_id, target_value)
    payload_before = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, target_id)
        and _tree_contains_text(payload, target_value),
        description="target сохранён до проверки no-op",
        timeout_ms=60_000,
    )
    before_target = copy.deepcopy(_persisted_text_item(payload_before, target_id))

    _focus_text_editor_for_typing(authed_page, target_id)
    _place_caret_in_text(authed_page, target_id, "Noop", 0)
    _paste_text_style(authed_page)
    authed_page.wait_for_timeout(1_000)

    payload_after = get_presentation_json(api_client, auth_token, presentation_id)
    after_target = _persisted_text_item(payload_after, target_id)
    assert _document_text(before_target.get("value")) == _document_text(after_target.get("value")), (
        f"Пустая selection range не должна приводить к модификации значения target: before={_document_text(before_target.get('value'))}, after={_document_text(after_target.get('value'))}"
    )
    assert _document_text(before_target.get("value")) == target_value
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-036c: bold and font size follow styled and plain caret runs")
def test_editor_text_blocks_toolbar_bold_and_size_follow_current_caret_run(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(
        authed_page,
        ui_base_url,
        editor_text_blocks_presentation,
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Styled plain")

    _select_text_range(authed_page, text_id, start=0, length=6)
    _apply_selected_text_style(authed_page, "Жирный")
    _click_toolbar_button(authed_page, "Text style")
    _select_text_range(authed_page, text_id, start=0, length=6)
    font_size = authed_page.get_by_role("menuitem", name="Set font size").locator("input")
    font_size.fill("32")
    font_size.press("Enter")

    _place_caret_in_text(authed_page, text_id, "Styled", 2)
    authed_page.wait_for_function(
        """(textId) => Boolean(window.__SLIDER_QA__?.getTextAriaSnapshot?.().items
            .find(item => String(item.id) === String(textId))?.toolbar)""",
        arg=text_id,
        timeout=10_000,
    )
    _click_toolbar_button(authed_page, "Text style")
    bold = authed_page.get_by_role("menuitemcheckbox", name="Жирный")
    expect(bold).to_be_checked()
    _click_toolbar_button(authed_page, "Text style")
    font_size = authed_page.get_by_role("toolbar", name="Text toolbar").get_by_role(
        "menuitem",
        name="Set font size",
    ).locator("input")
    expect(font_size).to_have_value("32", timeout=10_000)

    _place_caret_in_text(authed_page, text_id, "plain", 2)
    authed_page.wait_for_function(
        """(textId) => Boolean(window.__SLIDER_QA__?.getTextAriaSnapshot?.().items
            .find(item => String(item.id) === String(textId))?.toolbar)""",
        arg=text_id,
        timeout=10_000,
    )
    _click_toolbar_button(authed_page, "Text style")
    expect(bold).not_to_be_checked()
    _click_toolbar_button(authed_page, "Text style")
    expect(font_size).not_to_have_value("32")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-036d: color picker follows the current caret run")
@pytest.mark.xfail(
    strict=True,
    raises=CaretToolbarColorDefect,
    reason="BUG-24182-CARET-COLOR-STATE: semantic caret color is not selected in palette",
)
def test_editor_text_blocks_toolbar_color_follows_current_caret_run(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_text_blocks_editor(
        authed_page,
        ui_base_url,
        editor_text_blocks_presentation,
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Styled plain")
    _select_text_range(authed_page, text_id, start=0, length=6)
    _click_toolbar_button(authed_page, "Toggle color")
    accent1 = authed_page.get_by_role("radio", name="Select color accent1")
    accent1.click()
    wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        editor_text_blocks_presentation,
        lambda payload: _contains_text_item_id(payload, text_id)
        and _matches_theme_color(
            _text_leaf_mark_attrs(
                _persisted_text_item(payload, text_id).get("value"),
                "Styled",
                "textStyle",
            ).get("color"),
            "accent1",
            str(payload.get("colors", {}).get("accent1", "")),
        ),
        description="accent1 сохранён на styled run до проверки caret-state",
    )

    _select_text_range(authed_page, text_id, start=2, length=0)
    _click_toolbar_button(authed_page, "Toggle color")
    selected_class = accent1.get_attribute("class") or ""
    if "color_selection_bubble__selected" not in selected_class:
        raise CaretToolbarColorDefect(
            "Persisted styled run uses accent1, but its palette bubble is not selected: "
            f"class={selected_class!r}"
        )

    _click_toolbar_button(authed_page, "Toggle color")
    _select_text_range(authed_page, text_id, start=9, length=0)
    _click_toolbar_button(authed_page, "Toggle color")
    expect(accent1).not_to_have_class(re.compile(r"color_selection_bubble__selected"))
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-037: theme palette color updates semantic inline color live")
def test_editor_text_blocks_theme_palette_color_updates_inline_color_and_persists(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Theme plain")
    _select_text_range(authed_page, text_id, start=0, length=5)
    _click_toolbar_button(authed_page, "Toggle color")
    authed_page.get_by_role("radio", name="Select color accent1").click()
    _click_near_text_block_outside_selection(authed_page, text_id)

    initial_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id)
        and _matches_theme_color(
            _text_leaf_mark_attrs(
                _persisted_text_item(payload, text_id).get("value"),
                "Theme",
                "textStyle",
            ).get("color"),
            "accent1",
            str(payload.get("colors", {}).get("accent1", "")),
        ),
        description="inline accent1 сохранён до изменения палитры",
        timeout_ms=60_000,
    )
    initial_accent = str(initial_payload["colors"]["accent1"]).upper()
    assert _matches_theme_color(
        _text_leaf_mark_attrs(
            _persisted_text_item(initial_payload, text_id).get("value"),
            "Theme",
            "textStyle",
        ).get("color"),
        "accent1",
        initial_accent,
    )

    settings = authed_page.locator('[data-modal-type="settings"]')
    expect(settings).to_have_count(1)
    settings.click(trial=True)
    settings.click()
    _open_style_settings(authed_page)
    settings_page = authed_page.locator(".setting-page")
    expect(settings_page).to_be_visible(timeout=10_000)
    settings_page.get_by_text("Цвета:", exact=True).click()

    accent_input = settings_page.locator('[title="Акцент 1"] input[type="text"]')
    expect(accent_input).to_have_count(1)
    expect(accent_input).to_have_value(initial_accent.removeprefix("#"))
    accent_input.fill("0B6E4F")
    expect(accent_input).to_have_value("0B6E4F")
    settings_page.get_by_role("button", name="Сохранить", exact=True).click()
    settings_page.get_by_role("button", name="Назад", exact=True).click()
    expect(settings_page).to_be_hidden(timeout=10_000)

    persisted = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: str(payload.get("colors", {}).get("accent1", "")).upper()
        == "#0B6E4F",
        description="новый accent1 сохранён в палитре презентации",
        timeout_ms=60_000,
    )
    mark_color = _text_leaf_mark_attrs(
        _persisted_text_item(persisted, text_id).get("value"),
        "Theme",
        "textStyle",
    ).get("color")
    assert _matches_theme_color(mark_color, "accent1", "#0B6E4F")
    assert not _matches_theme_color(
        _text_leaf_mark_attrs(
            _persisted_text_item(persisted, text_id).get("value"),
            " plain",
            "textStyle",
        ).get("color"),
        "accent1",
        "#0B6E4F",
    )

    rendered = authed_page.evaluate(
        """(textId) => {
            const host = document.querySelector(`#editorLayer [data-text-id="${textId}"]`);
            const walker = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
                if (walker.currentNode.textContent === 'Theme') {
                    return getComputedStyle(walker.currentNode.parentElement).color;
                }
            }
            return null;
        }""",
        text_id,
    )
    assert rendered == "rgb(11, 110, 79)"

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    reloaded = get_presentation_json(api_client, auth_token, presentation_id)
    assert str(reloaded["colors"]["accent1"]).upper() == "#0B6E4F"
    assert _matches_theme_color(
        _text_leaf_mark_attrs(
            _persisted_text_item(reloaded, text_id).get("value"),
            "Theme",
            "textStyle",
        ).get("color"),
        "accent1",
        "#0B6E4F",
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-038: dragging a selected text block persists new geometry")
def test_editor_text_blocks_drag_moves_block_and_preserves_content(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Move independently")
    before_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id),
        description="text block сохранён до перемещения",
    )
    before = _persisted_text_item(before_payload, text_id)
    before_geometry = (float(before["left"]), float(before["top"]))

    _select_text_frame(authed_page, text_id)
    border = _selected_text_move_border(authed_page)
    box = border.bounding_box()
    assert box, "Не удалось определить selection-border text block для drag"
    start_x = box["x"] + box["width"] * 0.5
    start_y = box["y"] + 1
    authed_page.mouse.move(start_x, start_y)
    authed_page.mouse.down()
    authed_page.mouse.move(start_x + 150, start_y + 80, steps=12)
    authed_page.mouse.up()

    moved_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id)
        and (
            float(_persisted_text_item(payload, text_id).get("left", before_geometry[0])),
            float(_persisted_text_item(payload, text_id).get("top", before_geometry[1])),
        )
        != before_geometry,
        description="новая геометрия text block сохранена",
    )
    moved = _persisted_text_item(moved_payload, text_id)
    assert _document_text(moved.get("value")) == "Move independently"
    assert len(_persisted_text_items(moved_payload)) == 1

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    reloaded = _persisted_text_item(
        get_presentation_json(api_client, auth_token, presentation_id), text_id
    )
    assert (float(reloaded["left"]), float(reloaded["top"])) == (
        float(moved["left"]),
        float(moved["top"]),
    )
    assert _document_text(reloaded.get("value")) == "Move independently"
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-039: Ctrl-drag creates an independent text block clone")
def test_editor_text_blocks_control_drag_creates_independent_clone(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Clone independently")
    before_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: len(_persisted_text_items(payload)) == 1
        and _contains_text_item_id(payload, text_id),
        description="исходный text block сохранён до Ctrl-drag",
    )
    source_before = copy.deepcopy(_persisted_text_item(before_payload, text_id))

    _select_text_frame(authed_page, text_id)
    border = _selected_text_move_border(authed_page)
    box = border.bounding_box()
    assert box, "Не удалось определить selection-border text block для Ctrl-drag"
    start_x = box["x"] + box["width"] * 0.5
    start_y = box["y"] + 1
    authed_page.keyboard.down("Control")
    authed_page.mouse.move(start_x, start_y)
    authed_page.mouse.down()
    authed_page.mouse.move(start_x + 170, start_y + 90, steps=12)
    authed_page.mouse.up()
    authed_page.keyboard.up("Control")

    copied_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: len(_persisted_text_items(payload)) == 2,
        description="Ctrl-drag создал независимый text block",
    )
    items = _persisted_text_items(copied_payload)
    clone = next(item for item in items if str(item["id"]) != str(text_id))
    source_after = _persisted_text_item(copied_payload, text_id)
    assert _document_text(source_after.get("value")) == "Clone independently"
    assert _document_text(clone.get("value")) == "Clone independently"
    assert str(clone["id"]) != str(source_after["id"])
    assert (float(clone["left"]), float(clone["top"])) != (
        float(source_after["left"]),
        float(source_after["top"]),
    )
    assert (float(source_after["left"]), float(source_after["top"])) == (
        float(source_before["left"]),
        float(source_before["top"]),
    )

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    reloaded_items = _persisted_text_items(
        get_presentation_json(api_client, auth_token, presentation_id)
    )
    assert {str(item["id"]) for item in reloaded_items} == {
        str(source_after["id"]),
        str(clone["id"]),
    }
    assert all(
        _document_text(item.get("value")) == "Clone independently"
        for item in reloaded_items
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-040: mixed bullet and ordered items hydrate, edit and persist")
def test_editor_text_blocks_mixed_list_types_survive_edit_and_reload(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Маркированый список", "list_bullet")
    authed_page.keyboard.type("Bullet item")
    authed_page.keyboard.press("Enter")
    authed_page.keyboard.type("Ordered item")
    _click_near_text_block_outside_selection(authed_page, text_id)
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda value: _contains_text_item_id(value, text_id)
        and all(_tree_contains_text(value, text) for text in ("Bullet item", "Ordered item")),
        description="два list item сохранены до mixed-list fixture",
    )
    value = _persisted_text_item(payload, text_id)["value"]
    list_items = [
        node
        for node in value
        if isinstance(node, dict) and node.get("type") == "flatListItemUnordered"
    ]
    assert len(list_items) == 2, list_items
    list_items[1]["type"] = "flatListItemOrdered"
    list_items[1].setdefault("attrs", {})["counter"] = 1
    set_presentation_json(api_client, auth_token, presentation_id, payload)

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    editor = _text_editor(authed_page, text_id)
    expect(editor.locator("ul")).to_contain_text("Bullet item")
    expect(editor.locator("ol")).to_contain_text("Ordered item")
    ordered = editor.locator("ol li")
    expect(ordered).to_be_visible(timeout=10_000)
    ordered.click()
    authed_page.keyboard.press("End")
    authed_page.keyboard.insert_text(" edited")
    _click_near_text_block_outside_selection(authed_page, text_id)

    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda current: _contains_text_item_id(current, text_id)
        and _tree_contains_text(current, "Ordered item edited"),
        description="mixed list отредактирован и сохранён",
    )
    saved_types = [
        node.get("type")
        for node in _persisted_text_item(saved, text_id)["value"]
        if isinstance(node, dict) and str(node.get("type", "")).startswith("flatListItem")
    ]
    assert saved_types == ["flatListItemUnordered", "flatListItemOrdered"]

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    editor = _text_editor(authed_page, text_id)
    expect(editor.locator("ul")).to_contain_text("Bullet item")
    expect(editor.locator("ol")).to_contain_text("Ordered item edited")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-041: list marker color follows the first character")
def test_editor_text_blocks_marker_color_follows_first_character_and_persists(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Маркированый список", "list_bullet")
    _type_and_save_text(authed_page, text_id, "Marker color")
    _select_text_range(authed_page, text_id, start=0, length=1)
    _click_toolbar_button(authed_page, "Toggle color")
    authed_page.get_by_role("radio", name="Select color accent2").click()
    _click_near_text_block_outside_selection(authed_page, text_id)

    expected_color = str(
        get_presentation_json(api_client, auth_token, presentation_id)["colors"]["accent2"]
    ).upper()
    saved = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id)
        and _matches_theme_color(
            _text_leaf_mark_attrs(
                _persisted_text_item(payload, text_id).get("value"),
                "M",
                "textStyle",
            ).get("color"),
            "accent2",
            expected_color,
        ),
        description="accent2 первого символа списка сохранён",
    )
    assert not _matches_theme_color(
        _text_leaf_mark_attrs(
            _persisted_text_item(saved, text_id).get("value"),
            "arker color",
            "textStyle",
        ).get("color"),
        "accent2",
        expected_color,
    )

    marker_colors = _first_list_marker_and_leaf_color(authed_page, text_id)
    assert marker_colors["marker"] == marker_colors["firstLeaf"], marker_colors

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_text_object_contains(authed_page, text_id, "Marker color")
    marker_colors_after_reload = _first_list_marker_and_leaf_color(authed_page, text_id)
    assert marker_colors_after_reload["marker"] == marker_colors_after_reload["firstLeaf"], (
        marker_colors_after_reload
    )
    reloaded = _persisted_text_item(
        get_presentation_json(api_client, auth_token, presentation_id), text_id
    )
    assert _matches_theme_color(
        _text_leaf_mark_attrs(reloaded.get("value"), "M", "textStyle").get("color"),
        "accent2",
        expected_color,
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-042: Ctrl-hover selects the whole text block content")
@pytest.mark.xfail(
    strict=True,
    raises=ControlHoverSelectionDefect,
    reason="BUG-24182-CTRL-HOVER-SELECTION: Ctrl-hover does not select all text",
)
def test_editor_text_blocks_control_hover_selects_all_text(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(
        authed_page, ui_base_url, editor_text_blocks_presentation
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    expected_text = "Control hover selects all"
    _type_and_save_text(authed_page, text_id, expected_text)

    authed_page.keyboard.down("Control")
    _text_editor(authed_page, text_id).hover()
    try:
        authed_page.wait_for_function(
            "expected => window.getSelection()?.toString() === expected",
            arg=expected_text,
            timeout=10_000,
        )
    except PlaywrightTimeoutError as exc:
        selected_text = authed_page.evaluate("() => window.getSelection()?.toString() || ''")
        raise ControlHoverSelectionDefect(
            f"Ctrl-hover не выделил весь текст: selected={selected_text!r}"
        ) from exc
    finally:
        authed_page.keyboard.up("Control")

    assert _snapshot_item(authed_page, text_id)["editing"] is False
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-043: Alt-drag moves text without entering editing mode")
@pytest.mark.xfail(
    strict=True,
    raises=AltDragTextDefect,
    reason="BUG-24182-ALT-DRAG-TEXT: Alt-drag content does not move text without editing",
)
def test_editor_text_blocks_alt_drag_moves_without_editing(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "Alt drag without editing")
    before_payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda payload: _contains_text_item_id(payload, text_id),
        description="text block сохранён до Alt-drag",
    )
    before = _persisted_text_item(before_payload, text_id)
    before_geometry = (float(before["left"]), float(before["top"]))
    editor = _text_editor(authed_page, text_id)
    box = editor.bounding_box()
    assert box, "Не удалось определить содержимое text block для Alt-drag"
    start_x = box["x"] + box["width"] * 0.5
    start_y = box["y"] + box["height"] * 0.5

    authed_page.keyboard.down("Alt")
    authed_page.mouse.move(start_x, start_y)
    authed_page.mouse.down()
    authed_page.mouse.move(start_x + 140, start_y + 70, steps=12)
    authed_page.mouse.up()
    authed_page.keyboard.up("Alt")

    try:
        moved = wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            presentation_id,
            lambda payload: _contains_text_item_id(payload, text_id)
            and (
                float(_persisted_text_item(payload, text_id).get("left", before_geometry[0])),
                float(_persisted_text_item(payload, text_id).get("top", before_geometry[1])),
            )
            != before_geometry,
            description="Alt-drag переместил text block без editing",
        )
    except AssertionError as exc:
        actual = _persisted_text_item(
            get_presentation_json(api_client, auth_token, presentation_id), text_id
        )
        raise AltDragTextDefect(
            "Alt-drag не изменил geometry: "
            f"before={before_geometry}, actual={(actual.get('left'), actual.get('top'))}, "
            f"editing={_snapshot_item(authed_page, text_id).get('editing')}"
        ) from exc
    assert _document_text(_persisted_text_item(moved, text_id).get("value")) == (
        "Alt drag without editing"
    )
    assert _snapshot_item(authed_page, text_id)["editing"] is False
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-044: link popover stays visible at slide boundaries")
@pytest.mark.parametrize(
    ("left", "top"),
    (
        pytest.param(0, 0, id="top-left"),
        pytest.param(1400, 0, id="top-right"),
        pytest.param(0, 800, id="bottom-left"),
        pytest.param(1400, 800, id="bottom-right"),
    ),
)
def test_editor_text_blocks_link_popover_stays_inside_viewport_at_boundaries(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
    left,
    top,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    link_text = f"Boundary link {left} {top}"
    authed_page.keyboard.type(link_text)
    _text_editor(authed_page, text_id).select_text()
    _click_toolbar_button(authed_page, "Toggle link")
    form = authed_page.get_by_role("form", name="Link form")
    form.get_by_role("textbox", name="Link input").fill(
        f"https://example.com/boundary/{left}/{top}"
    )
    assert authed_page.evaluate(
        """() => {
            const node = document.querySelector('[role="form"][aria-label="Link form"]');
            if (!node) return false;
            node.requestSubmit();
            return true;
        }"""
    )
    _click_near_text_block_outside_selection(authed_page, text_id)
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda current: _contains_text_item_id(current, text_id)
        and _tree_contains_text(current, link_text),
        description="linked text block сохранён до boundary placement",
    )
    item = _persisted_text_item(payload, text_id)
    item["left"] = left
    item["top"] = top
    set_presentation_json(api_client, auth_token, presentation_id, payload)

    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_text_object_contains(authed_page, text_id, link_text)
    anchor = _text_editor(authed_page, text_id).locator("a[href]")
    expect(anchor).to_be_visible(timeout=10_000)
    anchor.hover()
    expect(form).to_be_visible(timeout=10_000)
    expect(form.get_by_role("button", name="Edit link")).to_be_visible()
    expect(form.get_by_role("button", name="Remove link")).to_be_visible()

    bounds = form.evaluate(
        """node => {
            const rect = node.getBoundingClientRect();
            return {
                left: rect.left,
                top: rect.top,
                right: rect.right,
                bottom: rect.bottom,
                viewportWidth: window.innerWidth,
                viewportHeight: window.innerHeight,
            };
        }"""
    )
    assert bounds["left"] >= 0, bounds
    assert bounds["top"] >= 0, bounds
    assert bounds["right"] <= bounds["viewportWidth"], bounds
    assert bounds["bottom"] <= bounds["viewportHeight"], bounds
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-045: group resize changes geometry without scaling text typography")
def test_editor_text_blocks_group_resize_preserves_typography(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    presentation_id = editor_text_blocks_presentation
    failures, console = _open_text_blocks_editor(authed_page, ui_base_url, presentation_id)
    text_ids: list[str] = []
    for index in range(2):
        text_id = _create_text_block(authed_page, "Основной текст", "main")
        value = f"Group resize typography {index + 1}"
        _type_and_save_text(authed_page, text_id, value)
        wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            presentation_id,
            lambda current, current_id=text_id, current_value=value: (
                _contains_text_item_id(current, current_id)
                and _tree_contains_text(
                    _persisted_text_item(current, current_id).get("value"),
                    current_value,
                )
            ),
            description=f"text block {index + 1} сохранён до group resize",
        )
        text_ids.append(text_id)

    payload = get_presentation_json(api_client, auth_token, presentation_id)
    for index, text_id in enumerate(text_ids):
        item = _persisted_text_item(payload, text_id)
        item["left"] = 240 + index * 720
        item["top"] = 260 + index * 140
        item["width"] = 520
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)

    before = get_presentation_json(api_client, auth_token, presentation_id)
    before_state = {
        text_id: {
            "geometry": tuple(
                float(_persisted_text_item(before, text_id).get(key, 0))
                for key in ("left", "top", "width", "height")
            ),
            "fontSize": _persisted_text_item(before, text_id).get("fontSize"),
            "runs": _document_text_style_sizes(
                _persisted_text_item(before, text_id).get("value")
            ),
        }
        for text_id in text_ids
    }

    _text_object(authed_page, text_ids[0]).click(position={"x": 2, "y": 2})
    authed_page.get_by_role("menuitem", name="Layer menu", exact=True).click()
    authed_page.get_by_role("option", name="Показать слои", exact=True).click()
    layers = authed_page.locator('[class*="layersMenuWorkingArea"]:visible')
    rows = layers.locator('span[title^="Текст "]').locator("..")
    expect(rows).to_have_count(2, timeout=10_000)
    rows.nth(0).click()
    rows.nth(1).click(modifiers=["Meta"])

    handle = authed_page.locator('[data-testid="ns-resize"]:visible')
    expect(handle).not_to_have_count(0, timeout=10_000)
    boxes = [candidate.bounding_box() for candidate in handle.all()]
    visible_boxes = [box for box in boxes if box]
    assert visible_boxes, "Не найдена resize-ручка group selection"
    top_handle = min(visible_boxes, key=lambda box: box["y"])
    x = top_handle["x"] + top_handle["width"] / 2
    y = top_handle["y"] + top_handle["height"] / 2
    authed_page.mouse.move(x, y)
    authed_page.mouse.down()
    authed_page.mouse.move(x, y - 90, steps=12)
    authed_page.mouse.up()

    changed = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda current: any(
            tuple(
                float(_persisted_text_item(current, text_id).get(key, 0))
                for key in ("left", "top", "width", "height")
            )
            != before_state[text_id]["geometry"]
            for text_id in text_ids
        ),
        description="group resize изменил геометрию text blocks",
    )
    for text_id in text_ids:
        item = _persisted_text_item(changed, text_id)
        assert item.get("fontSize") == before_state[text_id]["fontSize"]
        assert _document_text_style_sizes(item.get("value")) == before_state[text_id]["runs"]
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-046: opening slide layout change clears text selection")
def test_editor_text_blocks_layout_change_clears_text_selection(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(
        authed_page,
        ui_base_url,
        editor_text_blocks_presentation,
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.insert_text("Layout selection reset")
    _wait_for_snapshot_item_state(
        authed_page,
        text_id,
        expected_type="main",
        selected=True,
        editing=True,
    )

    change_layout = authed_page.get_by_role(
        "button",
        name="Сменить макет слайда",
        exact=True,
    )
    expect(change_layout).to_be_visible(timeout=10_000)
    expect(change_layout).to_be_enabled(timeout=10_000)
    change_layout.click(trial=True)
    change_layout.click()

    _wait_for_snapshot_item_state(
        authed_page,
        text_id,
        expected_type="main",
        selected=False,
        editing=False,
    )
    assert _active_editor_id(authed_page) != text_id
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-AI-TR-001: selected-text language picker is anchored and compact")
def test_editor_text_ai_language_picker_is_anchored_and_compact(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    api_client,
    auth_token,
):
    failures, console = _open_text_blocks_editor(
        authed_page,
        ui_base_url,
        editor_text_blocks_presentation,
    )
    presentation_id = editor_text_blocks_presentation
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    _type_and_save_text(authed_page, text_id, "текст")
    payload = wait_for_presentation_json(
        authed_page,
        api_client,
        auth_token,
        presentation_id,
        lambda current: _contains_text_item_id(current, text_id)
        and _tree_contains_text(current, "текст"),
        description="text block сохранён до compact geometry setup",
    )
    item = _persisted_text_item(payload, text_id)
    item["width"] = 140
    item["height"] = 48
    set_presentation_json(api_client, auth_token, presentation_id, payload)
    authed_page.reload(wait_until="domcontentloaded")
    _wait_for_text_blocks_editor_ready(authed_page)
    _wait_for_text_object_contains(authed_page, text_id, "текст")
    _click_locator_center(authed_page, _text_object(authed_page, text_id))
    _wait_for_snapshot_item_state(
        authed_page,
        text_id,
        expected_type="main",
        selected=True,
        editing=True,
    )

    _open_text_ai_language_picker(authed_page)
    geometry = _text_ai_language_picker_geometry(authed_page)
    allure.attach(
        json.dumps(geometry, ensure_ascii=False, indent=2),
        name="Геометрия языкового popover",
        attachment_type=allure.attachment_type.JSON,
    )
    allure.attach(
        authed_page.screenshot(),
        name="Языковой popover в Editor",
        attachment_type=allure.attachment_type.PNG,
    )

    panel = geometry["panelRect"]
    button = geometry["languageButtonRect"]
    viewport = geometry["viewport"]
    assert panel and button, f"Не получена геометрия языкового popover: {geometry}"
    violations = []
    if panel["width"] > 262:
        violations.append(f"ширина панели {panel['width']} > 262")
    if panel["height"] > 307:
        violations.append(f"высота панели {panel['height']} > 307")
    if button["height"] > 41:
        violations.append(f"высота строки языка {button['height']} > 41")
    if panel["left"] < 8 or panel["right"] > viewport["width"] - 8:
        violations.append("панель выходит за горизонтальные границы viewport")
    if panel["top"] < 8 or panel["bottom"] > viewport["height"] - 8:
        violations.append("панель выходит за вертикальные границы viewport")
    panel_center = panel["left"] + panel["width"] / 2
    ai_center = geometry["aiButtonRect"]["left"] + geometry["aiButtonRect"]["width"] / 2
    if abs(panel_center - ai_center) > 2:
        violations.append(
            f"центр панели смещён от T*: panel={panel_center}, ai={ai_center}"
        )
    assert not violations, (
        f"Нарушен контракт языкового popover: {violations}; geometry={geometry}"
    )
    assert not geometry["quickMenuVisible"], (
        "Список языков должен заменить вложенное AI-меню, сохранив основную "
        f"панель текста и активную T*: geometry={geometry}"
    )
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-AI-TR-001b: language picker remains inside supported desktop viewports")
@pytest.mark.parametrize("viewport", ({"width": 1440, "height": 900}, {"width": 1024, "height": 700}))
def test_editor_text_ai_language_picker_stays_inside_desktop_viewport(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
    viewport,
):
    authed_page.set_viewport_size(viewport)
    failures, console = _open_text_blocks_editor(
        authed_page,
        ui_base_url,
        editor_text_blocks_presentation,
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.insert_text("текст")
    _open_text_ai_language_picker(authed_page)

    geometry = _text_ai_language_picker_geometry(authed_page)
    panel = geometry["panelRect"]
    assert panel, f"Не получена геометрия языкового popover: {geometry}"
    assert panel["left"] >= 8 and panel["right"] <= viewport["width"] - 8
    assert panel["top"] >= 8 and panel["bottom"] <= viewport["height"] - 8
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-AI-TR-002: active T* control follows the translucent blue design state")
def test_editor_text_ai_button_active_state_matches_design(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(
        authed_page,
        ui_base_url,
        editor_text_blocks_presentation,
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.insert_text("текст")
    _click_toolbar_button(authed_page, "Toggle text ai")

    ai_button = authed_page.get_by_role("menuitem", name="Toggle text ai", exact=True)
    background = ai_button.evaluate("element => getComputedStyle(element).backgroundColor")
    allure.attach(background, name="Computed background активной T*", attachment_type=allure.attachment_type.TEXT)

    assert background.startswith("rgba("), (
        f"Активная T* должна иметь полупрозрачную синюю заливку, получено {background}"
    )
    channels = [float(value.strip()) for value in background.removeprefix("rgba(").removesuffix(")").split(",")]
    assert channels[2] > channels[0] and channels[2] > channels[1]
    assert 0 < channels[3] < 1
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor text blocks")
@allure.story("EDITOR-TEXT-AI-TR-003: search and language selection close translation popovers")
def test_editor_text_ai_language_search_and_selection_close_popovers(
    authed_page: Page,
    ui_base_url,
    editor_text_blocks_presentation,
):
    failures, console = _open_text_blocks_editor(
        authed_page,
        ui_base_url,
        editor_text_blocks_presentation,
    )
    text_id = _create_text_block(authed_page, "Основной текст", "main")
    authed_page.keyboard.insert_text("текст")

    _, search, _ = _open_text_ai_language_picker(authed_page)
    search.fill("АНГЛ")
    expect(search).to_have_value("АНГЛ")
    expect(authed_page.get_by_role("option", name="Translate text to Английский", exact=True)).to_be_visible()
    expect(authed_page.get_by_role("option", name="Translate text to Армянский", exact=True)).to_have_count(0)

    authed_page.get_by_role("option", name="Translate text to Английский", exact=True).click()
    expect(authed_page.get_by_placeholder("Начните вводить", exact=True)).to_have_count(0, timeout=10_000)
    expect(authed_page.get_by_role("option", name="Translate text", exact=True)).to_have_count(0)
    expect(authed_page.get_by_role("menuitem", name="Toggle text ai", exact=True)).to_be_visible()
    assert_editor_health(authed_page, failures, console)


@pytest.mark.ui
@allure.story("размеры шрифта совпадают после импорта Bank A и создания шаблона")
@pytest.mark.parametrize("starting_font_size", [None, 77], ids=["original", "77pt"])
def test_imported_psb_template_font_stepper_panels_agree(
    content_authed_page: Page, ui_base_url, api_client, content_auth_token, starting_font_size,
):
    """Оригинальный PPTX → свой шаблон → шаг размера → save/reopen."""
    import os
    from pathlib import Path
    from urllib.parse import parse_qs, urlsplit
    from tests.ui.test_editor_template_custom_font_generation import (
        _my_templates, _wait_for_new_template,
    )
    from tests.ui.test_editor_custom_fonts import _open_style_settings as open_import_style_settings

    source = Path(os.environ.get("SLIDER_QA_PPTX_SOURCE",
        str(Path(__file__).resolve().parents[2] / "data/pptx_test_files/psb-font-size.pptx")))
    assert source.is_file(), "TEST_DATA_LIMITATION: нужен оригинальный PPTX 28768"
    artifacts = Path(os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/psb-font-size"))
    if starting_font_size is not None:
        artifacts = artifacts / f"font-{starting_font_size}"
    artifacts.mkdir(parents=True, exist_ok=True)
    page = content_authed_page
    page.set_viewport_size({"width": 1920, "height": 1080})
    imported_id = template_id = None
    observation = {"task_id": 28768, "steps": [], "cleanup": {}}
    try:
        known = {int(t["id"]) for t in _my_templates(api_client, content_auth_token)}
        with page.expect_response(
            lambda response: "/api/v1/dashboard/presentation" in response.url
            and response.request.method == "GET", timeout=60_000,
        ):
            page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded")
        import_button = page.get_by_role("button").filter(has_text="Импорт презентации").last
        expect(import_button).to_be_visible(timeout=60_000)
        import_button.click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_be_visible(timeout=60_000)
        dialog.locator('input[type="file"]').set_input_files(str(source.resolve()))
        page.wait_for_url(re.compile(r"presentation_id=[1-9]\d*"), timeout=180_000)
        imported_id = int(parse_qs(urlsplit(page.url).query)["presentation_id"][0])
        observation["imported_id"] = imported_id
        expect(page.locator("#initial-loader")).to_be_hidden(timeout=120_000)
        open_import_style_settings(page, ui_base_url, imported_id)
        save_template = page.get_by_role("button", name="Сохранить как шаблон", exact=True)
        expect(save_template).to_be_visible(timeout=30_000)
        save_template.click()
        template = _wait_for_new_template(api_client, content_auth_token, known)
        template_id = int(template["web_id"])
        observation["template_id"] = template_id
        open_editor(page, f"{ui_base_url}/dashboard/edit_web_template?presentation_id={template_id}")
        def select_reported_slide():
            target = page.locator('#list div[data-order="19"]')
            for _ in range(8):
                if target.count():
                    target.locator('[class*="slidePreview"]').first.click()
                    return
                previous = page.locator('#list div[data-order]').count()
                page.locator('#list [data-id="scroll-slides"]').scroll_into_view_if_needed()
                page.wait_for_function(
                    "count => document.querySelectorAll('#list div[data-order]').length > count",
                    arg=previous, timeout=15_000,
                )
            raise RuntimeError("BLOCKED_TEST_PRECONDITION: исходный слайд19 не загружен")

        select_reported_slide()
        matching_hosts = page.locator('#editorLayer [role="textbox"]').filter(
            has_text="Мелкий текст с комментариями"
        )
        expect(matching_hosts.first).to_be_visible(timeout=30_000)
        colors = matching_hosts.evaluate_all(
            "nodes => nodes.map(el => [...el.querySelectorAll('span,p')].some(s => s.textContent.trim() && /^rgba?\\(255,\\s*255,\\s*255(?:,|\\))/.test(getComputedStyle(s).color)))"
        )
        assert any(colors), "BLOCKED_TEST_PRECONDITION: белая подпись исходного видео не найдена"
        host = matching_hosts.nth(colors.index(True))
        expect(host).to_be_visible(timeout=30_000)
        text_id = host.evaluate("el => el.closest('[data-text-id]')?.getAttribute('data-text-id')")
        assert text_id, "TEST_PRECONDITION: нет data-text-id оригинального блока"
        def select_reported_text():
            shield = page.locator(f'[data-yandex-hover-shield="{text_id}"]:visible')
            if shield.count():
                shield.click()
            else:
                host.click()
            content = host.locator('[contenteditable="true"]').first
            expect(content).to_be_focused(timeout=10_000)
            content.press("ControlOrMeta+A")

        select_reported_text()
        page.wait_for_function("() => Boolean(window.getSelection()?.toString())")
        toolbar = page.get_by_role("toolbar", name="Text toolbar").first
        quick = toolbar.get_by_role("menuitem", name="Set font size").locator("input")
        _open_selected_item_side_menu(page)
        # Повторный клик внутри группы меняет sidebar target; сохраняем текстовое выделение.
        host.locator('[contenteditable="true"]').first.press("ControlOrMeta+A")
        observation["side_controls"] = page.locator("input:visible").evaluate_all(
            "inputs => inputs.map(x => ({type:x.type,min:x.min,max:x.max,value:x.value}))"
        )
        side = page.locator('input[type="number"][min="1"][max="99999"]:visible').filter(
            visible=True
        )
        expect(side).to_have_count(1)
        expect(quick).to_be_visible()

        def record(label):
            sizes = host.evaluate("el => Array.from(el.querySelectorAll('span,p')).filter(x => x.textContent.trim()).map(x => getComputedStyle(x).fontSize)")
            row = {"label": label, "quick_pt": quick.input_value(), "side_pt": side.input_value(), "rendered_px": sizes}
            observation["steps"].append(row)
            expect(side).to_have_value(row["quick_pt"], timeout=10_000)
            # Candidate: src/utils/constants/items.ts, PX_TO_PT_FACTOR = 2.04.
            expected_px = float(row["quick_pt"]) * 2.04
            assert sizes and any(abs(float(size.removesuffix("px")) - expected_px) <= 1 for size in sizes), row
            return float(row["quick_pt"])

        if starting_font_size is not None:
            quick.fill(str(starting_font_size))
            quick.press("Enter")
            expect(quick).to_have_value(str(starting_font_size))
            expect(side).to_have_value(str(starting_font_size))
            host.locator('[contenteditable="true"]').first.press("ControlOrMeta+A")
        baseline = record("до изменения")
        side_control = page.locator('div[class*="snow_input_"]').filter(has=side)
        expect(side_control).to_have_count(1)
        side_control.get_by_role("button", name="Increment value", exact=True).click()
        expect(side).to_have_value(str(int(baseline + 1)), timeout=10_000)
        record("side +1: исходный сценарий видео")
        side_control.get_by_role("button", name="Decrement value", exact=True).click()
        expect(side).to_have_value(str(int(baseline)), timeout=10_000)
        record("side -1: исходный сценарий видео")
        increment = toolbar.get_by_role("button", name="Increment value", exact=True)
        expect(increment).to_have_count(1)
        increment.click()
        expect(quick).to_have_value(str(int(baseline + 1)), timeout=10_000)
        record("quick +1")
        decrement = toolbar.get_by_role("button", name="Decrement value", exact=True)
        decrement.click()
        expect(quick).to_have_value(str(int(baseline)), timeout=10_000)
        record("quick -1")
        page.screenshot(path=str(artifacts / "panels-after-step.png"))
        _click_near_text_block_outside_selection(page, text_id)
        persisted = wait_for_presentation_json(
            page, api_client, content_auth_token, template_id,
            lambda payload: _contains_text_item_id(payload, text_id),
            description="импортированный текст сохранён в своём шаблоне",
        )
        observation["persisted_item"] = _persisted_text_item(persisted, text_id)
        page.reload(wait_until="domcontentloaded")
        select_reported_slide()
        expect(host).to_be_visible(timeout=60_000)
        select_reported_text()
        _open_selected_item_side_menu(page)
        host.locator('[contenteditable="true"]').first.press("ControlOrMeta+A")
        expect(quick).to_have_value(str(int(baseline)), timeout=10_000)
        record("после reopen")
        observation["result"] = "PASS"
    except Exception as error:
        observation["error_type"] = type(error).__name__
        observation["url_path"] = urlsplit(page.url).path
        observation["controls"] = page.locator('button,input[type="file"],[role="dialog"]').evaluate_all(
            "nodes => nodes.map(n => ({tag:n.tagName,role:n.getAttribute('role'),text:n.innerText,accept:n.getAttribute('accept')}))"
        )
        page.screenshot(path=str(artifacts / "font-stepper-failure.png"))
        raise
    finally:
        page.goto("about:blank")
        for name, owned_id in (("template", template_id), ("imported", imported_id)):
            if owned_id is not None:
                try:
                    delete_presentation(api_client, content_auth_token, owned_id, owner="qa28768-psb")
                    observation["cleanup"][name] = "deleted"
                except Exception as error:
                    observation["cleanup"][name] = {"active_owned_id": owned_id, "error_type": type(error).__name__}
        (artifacts / "font-stepper-runtime.json").write_text(
            json.dumps(observation, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def _legacy_visible_image_pixels(source_png, rendered_png):
    """Сравнить расположение видимых пикселей; допускается перекрытие соседней фигурой."""
    import io
    from collections import Counter
    from PIL import Image, ImageOps

    actual = Image.open(io.BytesIO(rendered_png)).convert("RGB")
    reference = ImageOps.fit(Image.open(io.BytesIO(source_png)).convert("RGB"), actual.size)
    expected = list(reference.resize((64, 40)).getdata())
    observed = list(actual.resize((64, 40)).getdata())
    matches = Counter()
    total = 0
    for y in range(4, 36):
        for x in range(6, 58):
            index = y * 64 + x
            total += 1
            if max(abs(a - b) for a, b in zip(expected[index], observed[index])) <= 48:
                matches[tuple(channel // 32 for channel in observed[index])] += 1
    matching = sum(matches.values())
    varied_colors = sum(count >= 2 for count in matches.values())
    return {"spatial_pixel_agreement": round(matching / total, 4),
            "matching_pixels": matching, "sampled_pixels": total,
            "matching_supported_colors": varied_colors,
            "visible": matching / total >= 0.30 and varied_colors >= 8}


def _prepare_legacy_group_images(api_client, token, payload, owned_files, receipts, directory, reference_images):
    """Перенести реальные PNG на стенд, меняя только media четырех legacy-фигур."""
    from urllib.parse import urlparse

    headers = {"Authorization": f"Bearer {token}"}
    slide = next(slide for slide in payload["slides"] if slide["id"] == 14)
    expected = {6297: "3033853", 6300: "3033918", 6303: "3035121", 6306: "3035130"}
    def walk(value):
        if isinstance(value, dict):
            yield value
            for child in value.values():
                yield from walk(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk(child)
    images = {}
    for item in walk(slide):
        if item.get("type") != "shape" or item.get("id") not in expected:
            continue
        item_id = item["id"]
        source_path = f"/static/cloud/library/6240/{expected[item_id]}.png"
        assert item.get("backgroundImage") == source_path and "isFilled" not in item
        original = copy.deepcopy(item)
        response = api_client.get("https://slider-ai.ru" + source_path)
        if response.status_code != 200 or not response.content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError(f"TEST_DATA_LIMITATION: original PNG {item_id} HTTP {response.status_code}")
        source_bytes = response.content
        source_hash = hashlib.sha256(source_bytes).hexdigest()
        upload = api_client.post(
            "/api/v1/library/files/upload", headers=headers, data={"dir": directory},
            files={"files": (f"legacy-{expected[item_id]}.png", source_bytes, "image/png")},
        )
        if upload.status_code != 200:
            raise RuntimeError(f"TEST_DATA_LIMITATION: PNG upload HTTP {upload.status_code}")
        body = upload.json()
        results = body.get("data", {}).get("results", [])
        for result in results:
            if result.get("id_file"):
                owned_files.append(int(result["id_file"]))
        if body.get("success") is not True or len(results) != 1 or not results[0].get("src"):
            raise RuntimeError("TEST_DATA_LIMITATION: PNG upload не подтвердил один src/id_file")
        result = results[0]
        if not result.get("id_file"):
            raise RuntimeError("TEST_DATA_LIMITATION: PNG upload без cleanup ID")
        # link — публичный ресурс; src включает виртуальную папку библиотеки. API возвращает их без ведущего /.
        media_path = "/" + urlparse(result.get("link") or result["src"]).path.lstrip("/")
        if not media_path.startswith("/static/cloud/library/"):
            raise RuntimeError("TEST_DATA_LIMITATION: PNG upload вернул неподдержанный media path")
        readback = api_client.get(media_path)
        if readback.status_code != 200 or hashlib.sha256(readback.content).hexdigest() != source_hash:
            raise RuntimeError(f"TEST_DATA_LIMITATION: PNG {item_id} read-back не сохранил исходные байты")
        item["backgroundImage"] = media_path
        unchanged = copy.deepcopy(item)
        unchanged["backgroundImage"] = original["backgroundImage"]
        assert unchanged == original and "isFilled" not in item, "Подготовка изменила legacy-структуру"
        images[item_id] = media_path
        reference_images[item_id] = source_bytes
        receipts.append({"shape_id": item_id, "original_path": source_path, "source_sha256": source_hash,
                         "bytes": len(source_bytes), "uploaded_id": int(result["id_file"]),
                         "uploaded_path": media_path, "readback": "EXACT_BYTES"})
    assert set(images) == set(expected), "TEST_DATA_LIMITATION: не подготовлены все четыре PNG"
    return images


def _cleanup_legacy_group_images(api_client, token, owned_files, directory):
    """Удалить только ID этой подготовки, подтвердить отсутствие в дереве библиотеки."""
    headers = {"Authorization": f"Bearer {token}"}
    errors = []
    for file_id in owned_files:
        response = api_client.delete(f"/api/library/explorer/source/{file_id}", headers=headers)
        if response.status_code != 200 or response.json().get("success") is not True:
            errors.append(f"own file {file_id}: HTTP {response.status_code}")
    response = api_client.client.request("DELETE", "/api/v1/library/folder", json={"id": f"dir:{directory}"}, headers=headers)
    tree_response = api_client.get("/api/v3/library/tree", headers=headers)
    if tree_response.status_code != 200:
        errors.append(f"cleanup tree: HTTP {tree_response.status_code}")
    else:
        tree = tree_response.json().get("data", {}).get("tree", {})
        if f"dir-{directory}" in tree:
            errors.append("own PNG folder remains")
        def contains_owned(value):
            if isinstance(value, dict):
                if str(value.get("id")) in {str(file_id) for file_id in owned_files}:
                    return True
                return any(contains_owned(child) for child in value.values())
            if isinstance(value, list):
                return any(contains_owned(child) for child in value)
            return False
        if contains_owned(tree):
            errors.append("own PNG IDs remain in library tree")
    assert not errors, "OWN_RESOURCE_CLEANUP_BLOCKED: " + "; ".join(errors)


@allure.story("EDITOR-LEGACY-RENDER: изображения групп и символы старых презентаций")
@pytest.mark.ui
@pytest.mark.parametrize("source_id,slide_id", [(705897, 14), (717514, 45)])
@pytest.mark.skipif(
    not os.getenv("SLIDER_QA_LEGACY_SOURCE_DIR"),
    reason="TEST_DATA_UNAVAILABLE: укажите SLIDER_QA_LEGACY_SOURCE_DIR с локальными исходными снимками",
)
def test_reported_legacy_content_renders_and_survives_reopen(
    content_authed_page, ui_base_url, api_client, content_auth_token, source_id: int, slide_id: int,
):
    """Читаем снимок оригинала; API и UI работают владельцем одноразовой копии."""
    authed_page = content_authed_page
    import os
    from pathlib import Path
    from urllib.parse import urljoin, urlparse
    from uuid import uuid4

    evidence_dir = Path(os.getenv("SLIDER_QA_EVIDENCE_DIR", "test-results/legacy-data"))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    source_dir = Path(os.environ["SLIDER_QA_LEGACY_SOURCE_DIR"])
    payload = json.loads((source_dir / f"legacy-source-{source_id}.json").read_text())
    source_digest = _presentation_fingerprint(payload)

    def walk(value):
        if isinstance(value, dict):
            yield value
            for child in value.values():
                yield from walk(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk(child)

    target_slide = next(slide for slide in payload["slides"] if slide["id"] == slide_id)
    shapes = [item for item in walk(target_slide) if item.get("type") == "shape"
              and item.get("id") in (6297, 6300, 6303, 6306)]
    if source_id == 705897:
        assert len(shapes) == 4 and all("isFilled" not in shape for shape in shapes)
    else:
        assert any(item.get("text") == "&gt;40" for item in walk(target_slide))

    result = {"source_id": source_id, "slide_id": slide_id, "source_digest": source_digest,
              "phase": "STARTED", "checks": [], "media_preparation": []}
    copy_id = None
    owned_files = []
    media_directory = f"qa-legacy-28820-{uuid4().hex[:10]}"
    images = {}
    reference_images = {}
    try:
        if source_id == 705897:
            images = _prepare_legacy_group_images(
                api_client, content_auth_token, payload, owned_files, result["media_preparation"], media_directory, reference_images,
            )
        copy_id = create_disposable_presentation(api_client, content_auth_token)
        result["copy_id"] = copy_id
        set_presentation_json(api_client, content_auth_token, copy_id, payload)
        persisted = get_presentation_json(api_client, content_auth_token, copy_id)
        assert persisted["slides"] == payload["slides"], "TEST_DATA_LIMITATION: read-back изменил исходные слайды"
        failures, console = open_editor(authed_page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={copy_id}")

        def inspect_render(label):
            thumbnail = authed_page.locator(f'div[data-id="{slide_id}"][data-order]').first
            expect(thumbnail).to_be_visible(timeout=30_000)
            thumbnail.click()
            if source_id == 717514:
                text = authed_page.locator('#editorLayer #item_parent[data-id="9141"]')
                expect(text).to_be_visible(timeout=30_000)
                result["checks"].append({"phase": label, "visible_text": text.inner_text()})
                authed_page.screenshot(path=str(evidence_dir / f"legacy-{source_id}-{label}.png"))
                expect(text).to_contain_text(">40")
                assert "&gt;" not in text.inner_text()
                observed = {"visible_text": text.inner_text()}
            else:
                observed = authed_page.evaluate("""() => [6297,6300,6303,6306].map(id => {
                    const root=document.querySelector('#editorLayer #item_parent[data-id="'+id+'"]');
                    return {id,found:!!root,html:root?.outerHTML?.slice(0,18000)};
                })""")
                assert all(item["found"] for item in observed), "Не найдены фигуры исходной группы"
                for item in observed:
                    root = authed_page.locator(f'#editorLayer #item_parent[data-id="{item["id"]}"]')
                    resource = root.locator("svg image").first.get_attribute("href")
                    assert resource, "SVG не ссылается на исходное изображение"
                    reference = next(value for value in result["media_preparation"] if value["shape_id"] == item["id"])
                    if resource.startswith("blob:"):
                        item["blob_resource"] = authed_page.evaluate("""async url => {
                            const response=await fetch(url), bytes=await response.arrayBuffer();
                            const hash=await crypto.subtle.digest('SHA-256',bytes);
                            return {status:response.status,bytes:bytes.byteLength,
                                sha256:[...new Uint8Array(hash)].map(x=>x.toString(16).padStart(2,'0')).join('')};
                        }""", resource)
                        result["checks"].append({"phase": label,"shape_id":item["id"],"blob_resource":item["blob_resource"]})
                        assert item["blob_resource"]["sha256"] == reference["source_sha256"], "Blob изображения отличается от исходного PNG"
                    else:
                        assert urlparse(resource).path == images[item["id"]], "SVG ссылается не на подготовленное оригинальное изображение"
                    # Точные байты проверены при upload read-back; видимость проверяем ниже.
                    # Снимок реальной фигуры сохраняет clipping/mask/opacity браузера.
                    import time
                    deadline = time.monotonic() + 60
                    while True:
                        rendered_png = root.screenshot(path=str(evidence_dir / f"legacy-{source_id}-{item['id']}-{label}.png"))
                        item["pixel_oracle"] = _legacy_visible_image_pixels(reference_images[item["id"]], rendered_png)
                        if item["pixel_oracle"]["visible"] or time.monotonic() >= deadline:
                            break
                        authed_page.wait_for_timeout(150)
                    result["checks"].append({"phase": label, "shape_id": item["id"], "pixel_oracle": item["pixel_oracle"]})
                    assert item["pixel_oracle"]["visible"], (
                        f"Изображение {item['id']} не подтверждено видимыми пикселями: {item['pixel_oracle']}"
                    )
            authed_page.screenshot(path=str(evidence_dir / f"legacy-{source_id}-{label}.png"))
            result["checks"].append({"phase": label, "observed": observed})

        inspect_render("initial")
        if source_id == 717514:
            # Сохраняем UI-правку групповой оболочки без изменения исходной структуры текста.
            neighbour = next(slide for slide in payload["slides"] if slide["id"] != slide_id)
            authed_page.locator(f'div[data-id="{neighbour["id"]}"][data-order]').first.click()
            inspect_render("return_to_slide")
            group = next(item for item in target_slide["items"] if item["id"] == 9155)
            before_left = group["left"]
            group_host = authed_page.locator('#editorLayer #item_parent[data-id="9155"]')
            before_box = group_host.bounding_box()
            assert before_box is not None
            start_x, start_y = before_box["x"] + 12, before_box["y"] + 12
            authed_page.mouse.move(start_x, start_y)
            authed_page.mouse.down()
            authed_page.mouse.move(start_x + 30, start_y, steps=12)
            authed_page.mouse.up()
            after_box = group_host.bounding_box()
            result["group_drag"] = {"before": before_box, "after": after_box}
            assert after_box is not None and after_box["x"] > before_box["x"] + 5, result["group_drag"]
            authed_page.locator(f'div[data-id="{neighbour["id"]}"][data-order]').first.click()
            saved = wait_for_presentation_json(
                authed_page, api_client, content_auth_token, copy_id,
                lambda current: any(item.get("id") == 9155 and item.get("left") != before_left
                                    for item in walk(current)),
                description="группа исходного текста перемещена через UI и сохранена",
                timeout_ms=60_000,
            )
            result["saved_group_left"] = next(item["left"] for item in walk(saved) if item.get("id") == 9155)
            result["review_gaps"] = ["Ввод в текст 9141 внутри вложенной группы не проверен; сохранение проверено после перемещения внешней группы"]
        authed_page.reload(wait_until="domcontentloaded")
        inspect_render("reopen")
        if source_id == 717514:
            assert any(item.get("id") == 9155 and item.get("left") != before_left
                       for item in walk(get_presentation_json(api_client, content_auth_token, copy_id)))
        result["phase"] = "OBSERVED"
        result["console_errors"] = console
        result["failed_requests"] = failures
    except Exception as exc:
        result["error_type"] = type(exc).__name__
        authed_page.screenshot(path=str(evidence_dir / f"legacy-{source_id}-failure.png"))
        raise
    finally:
        authed_page.goto("about:blank")
        cleanup_errors = []
        if copy_id is not None:
            try:
                delete_presentation(api_client, content_auth_token, copy_id)
                result["cleanup"] = "deleted_own_copy"
            except Exception as exc:
                cleanup_errors.append(f"copy cleanup: {type(exc).__name__}")
        if owned_files:
            try:
                _cleanup_legacy_group_images(api_client, content_auth_token, owned_files, media_directory)
                result["media_cleanup"] = "own_files_and_folder_absent"
            except Exception as exc:
                cleanup_errors.append(str(exc))
        result["cleanup_errors"] = cleanup_errors
        (evidence_dir / f"legacy-runtime-{source_id}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        assert not cleanup_errors, "OWN_RESOURCE_CLEANUP_BLOCKED: " + "; ".join(cleanup_errors)


@allure.story("EDITOR-LEGACY-NESTED-EDIT: ввод в исходный текст вложенной группы")
@pytest.mark.ui
@pytest.mark.skipif(
    not os.getenv("SLIDER_QA_LEGACY_SOURCE_DIR"),
    reason="TEST_DATA_UNAVAILABLE: укажите SLIDER_QA_LEGACY_SOURCE_DIR с локальными исходными снимками",
)
def test_reported_nested_legacy_text_accepts_input_and_persists(
    content_authed_page, ui_base_url, api_client, content_auth_token,
):
    """UI-ввод в 9141 без разгруппировки; API readback, возврат и reopen."""
    import os
    from pathlib import Path

    page = content_authed_page
    evidence_dir = Path(os.getenv("SLIDER_QA_EVIDENCE_DIR", "test-results/legacy-data"))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    source = Path(os.environ["SLIDER_QA_LEGACY_SOURCE_DIR"]) / "legacy-source-717514.json"
    payload = json.loads(source.read_text())
    original = _persisted_text_item(payload, "9141")
    assert original["parentId"] == 9154 and "&gt;40" in json.dumps(original["value"])
    result = {"source_id": 717514, "slide_id": 45, "text_id": 9141, "checks": []}
    copy_id = None
    try:
        copy_id = create_disposable_presentation(api_client, content_auth_token)
        result["copy_id"] = copy_id
        set_presentation_json(api_client, content_auth_token, copy_id, payload)
        assert get_presentation_json(api_client, content_auth_token, copy_id)["slides"] == payload["slides"]
        failures, console = open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={copy_id}")
        slide = page.locator('div[data-id="45"][data-order]').first
        expect(slide).to_be_visible(timeout=30_000)
        slide.click()
        host = page.locator('#editorLayer #item_parent[data-id="9141"]')
        expect(host).to_be_visible(timeout=30_000)
        expect(host).to_contain_text(">40")
        assert "&gt;" not in host.inner_text()
        result["checks"].append({"phase": "initial", "text": host.inner_text()})
        (evidence_dir / "nested-before.html").write_text(host.evaluate("n => n.outerHTML"))
        # contenteditable существует и под защитным слоем; видимость не равна доступности.
        editor = host.locator('[contenteditable="true"]').first
        reachable = False
        for _ in range(4):
            box = host.bounding_box()
            assert box
            page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            try:
                editor.click(trial=True, timeout=1_500)
                reachable = True
                break
            except PlaywrightTimeoutError:
                pass
        result["input_entry"] = "mouse" if reachable else None
        if not reachable:
            # Tab — штатная клавиатурная навигация, без DOM focus и снятия защиты.
            for _ in range(40):
                page.keyboard.press("Tab")
                if editor.evaluate("n => n === document.activeElement || n.contains(document.activeElement)"):
                    reachable = True
                    result["input_entry"] = "keyboard-tab"
                    break
        if not reachable:
            protection = host.evaluate("""n => {
                const parents=[];
                for(let p=n.parentElement;p;p=p.parentElement) {
                    if(p.id==='item_parent' && p.dataset.type==='msoGroup') {
                        parents.push({id:p.dataset.id,locked:[...p.children].some(
                            c=>[...c.classList].some(x=>/^locked[-_]/.test(x)))});
                    }
                }
                return parents;
            }""")
            assert protection and all(p["locked"] for p in protection), protection
            result.update(status="BLOCKED", classification="PRODUCT_CAPABILITY",
                          protection=protection,
                          reason="NATIVE_MSO_TEXT_EDIT_UNAVAILABLE: защитный слой обычной MSO-группы не допускает прямой UI-ввод")
            result["persisted_unchanged"] = _persisted_text_item(
                get_presentation_json(api_client, content_auth_token, copy_id), "9141")["value"]
            page.screenshot(path=str(evidence_dir / "nested-protected.png"))
            pytest.skip(result["reason"])
        expect(editor).to_be_visible(timeout=15_000)
        if result["input_entry"] == "mouse":
            editor.click(timeout=3_000)
        assert editor.evaluate("n => n === document.activeElement || n.contains(document.activeElement)")
        page.keyboard.press("ControlOrMeta+End")
        page.keyboard.insert_text("1")
        expect(host).to_contain_text(">401")
        result["checks"].append({"phase": "typed", "text": host.inner_text()})
        page.screenshot(path=str(evidence_dir / "nested-typed.png"))
        neighbour = next(s for s in payload["slides"] if s["id"] != 45)
        page.locator(f'div[data-id="{neighbour["id"]}"][data-order]').first.click()
        saved = wait_for_presentation_json(
            page, api_client, content_auth_token, copy_id,
            lambda p: _tree_contains_text(_persisted_text_item(p, "9141")["value"], ">401"),
            description="UI-ввод в исходный текст 9141 сохранён", timeout_ms=60_000,
        )
        item = _persisted_text_item(saved, "9141")
        assert item["parentId"] == 9154
        assert "&gt;" not in json.dumps(item["value"])
        saved_slide = next(s for s in saved["slides"] if s["id"] == 45)
        outer = next(i for i in saved_slide["items"] if i["id"] == 9155)
        inner = next(i for i in outer["shape_container"] if i["id"] == 9154)
        assert any(i["id"] == 9141 for i in inner["shape_container"])
        result["checks"].append({"phase": "saved", "value": item["value"], "parents": [9155, 9154]})
        slide.click()
        expect(host).to_contain_text(">401")
        result["checks"].append({"phase": "return_to_slide", "text": host.inner_text()})
        page.reload(wait_until="domcontentloaded")
        expect(slide).to_be_visible(timeout=30_000)
        slide.click()
        expect(host).to_contain_text(">401", timeout=30_000)
        assert "&gt;" not in host.inner_text()
        reread = _persisted_text_item(get_presentation_json(api_client, content_auth_token, copy_id), "9141")
        assert _tree_contains_text(reread["value"], ">401") and reread["parentId"] == 9154
        result["checks"].append({"phase": "reopen", "text": host.inner_text()})
        result.update(status="PASS", console_errors=console, failed_requests=failures)
        page.screenshot(path=str(evidence_dir / "nested-reopened.png"))
    except Exception as error:
        result.update(status="FAIL", error_type=type(error).__name__, error=str(error)[:1500])
        (evidence_dir / "nested-last-ui.txt").write_text(page.locator("body").inner_text())
        page.screenshot(path=str(evidence_dir / "nested-failure.png"))
        raise
    finally:
        page.goto("about:blank")
        if copy_id is not None:
            delete_presentation(api_client, content_auth_token, copy_id)
            result["cleanup"] = "deleted_own_copy"
        (evidence_dir / "nested-edit-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))


@allure.story("EDITOR-LEGACY-UNGROUP-EDIT: исходный текст после разгруппировки")
@pytest.mark.ui
@pytest.mark.skipif(
    not os.getenv("SLIDER_QA_LEGACY_SOURCE_DIR"),
    reason="TEST_DATA_UNAVAILABLE: укажите SLIDER_QA_LEGACY_SOURCE_DIR с локальными исходными снимками",
)
def test_reported_legacy_text_after_ungroup_accepts_input_and_persists(
    content_authed_page, ui_base_url, api_client, content_auth_token,
):
    """UI-разгруппировка 9155/9154, ввод в исходный 9141 и сохранение/reopen."""
    import os
    from pathlib import Path

    page = content_authed_page
    evidence_dir = Path(os.environ["SLIDER_QA_EVIDENCE_DIR"])
    evidence_dir.mkdir(parents=True, exist_ok=True)
    source = Path(os.environ["SLIDER_QA_LEGACY_SOURCE_DIR"]) / "legacy-source-717514.json"
    payload = json.loads(source.read_text())
    result = {"source_id": 717514, "text_id": 9141, "checks": []}
    copy_id = None
    try:
        copy_id = create_disposable_presentation(api_client, content_auth_token)
        result["copy_id"] = copy_id
        set_presentation_json(api_client, content_auth_token, copy_id, payload)
        assert get_presentation_json(api_client, content_auth_token, copy_id)["slides"] == payload["slides"]
        failures, console = open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={copy_id}")
        slide = page.locator('div[data-id="45"][data-order]').first
        expect(slide).to_be_visible(timeout=30_000)
        slide.click()
        host = page.locator('#editorLayer #item_parent[data-id="9141"]')
        expect(host).to_be_visible(timeout=30_000)
        expect(host).to_contain_text(">40")
        for _ in range(2):
            # Разгруппировка переназначает ID; отслеживаем единственный исходный >40.
            before_id = int(host.get_attribute("data-id"))
            group_id = host.evaluate("""n => {
                const ids=[];
                for(let p=n.parentElement;p;p=p.parentElement)
                    if(p.id==='item_parent' && p.dataset.type==='msoGroup') ids.push(p.dataset.id);
                return ids.at(-1);
            }""")
            assert group_id, "До ввода ожидаются две исходные родительские группы"
            group = page.locator(f'#editorLayer #item_parent[data-id="{group_id}"]')
            expect(group).to_be_visible()
            page.locator("#editorLayer #board").click(position={"x": 1100, "y": 610})
            group.click(position={"x": 12, "y": 12})
            page.keyboard.press("ControlOrMeta+Shift+G")
            expect(group).to_have_count(0, timeout=15_000)
            host = page.locator('#editorLayer #item_parent[data-type="text"]').filter(
                has=page.locator('#content').filter(has_text=re.compile(r"^\s*>40\s*$")))
            expect(host).to_have_count(1, timeout=15_000)
            expect(host).to_be_visible()
            result["checks"].append({"phase": "ungrouped", "group_id": group_id,
                                     "before_text_id": before_id, "after_text_id": host.get_attribute("data-id")})
            print(f"UNGROUP {group_id}: source text {before_id} → {host.get_attribute('data-id')}", flush=True)
        assert host.evaluate("n => !n.parentElement.closest('#item_parent[data-type=\"msoGroup\"]')")
        live_text_id = host.get_attribute("data-id")
        result["live_text_id"] = live_text_id
        host = page.locator(f'#editorLayer #item_parent[data-id="{live_text_id}"]')
        before_edit = wait_for_presentation_json(
            page, api_client, content_auth_token, copy_id,
            lambda p: _contains_text_item_id(p, live_text_id) and not _persisted_text_item(p, live_text_id).get("parentId"),
            description="Обе UI-разгруппировки сохранены перед вводом", timeout_ms=60_000,
        )
        neighbours = {str(i["id"]): i["value"] for i in _persisted_text_items(before_edit)
                      if str(i["id"]) != live_text_id}
        host.click()
        editor = host.locator('[contenteditable="true"]').first
        editor.click()
        expect(editor).to_be_focused()
        page.keyboard.press("ControlOrMeta+A")
        page.keyboard.press("ArrowRight")
        page.keyboard.insert_text("1")
        expect(host).to_contain_text(">401")
        result["checks"].append({"phase": "typed", "text": host.inner_text()})
        print("TEXT 9141: >40 → >401 through UI", flush=True)
        page.screenshot(path=str(evidence_dir / "ungroup-typed.png"))
        neighbour = next(s for s in payload["slides"] if s["id"] != 45)
        page.locator(f'div[data-id="{neighbour["id"]}"][data-order]').first.click()
        saved = wait_for_presentation_json(
            page, api_client, content_auth_token, copy_id,
            lambda p: _tree_contains_text(_persisted_text_item(p, live_text_id)["value"], ">401"),
            description="Текст 9141 после UI-разгруппировки и ввода сохранён", timeout_ms=60_000,
        )
        item = _persisted_text_item(saved, live_text_id)
        assert not item.get("parentId") and "&gt;" not in json.dumps(item["value"])
        assert {str(i["id"]): i["value"] for i in _persisted_text_items(saved)
                if str(i["id"]) != live_text_id} == neighbours, "Изменился соседний текст"
        result["checks"].append({"phase": "saved", "value": item["value"], "parentId": item.get("parentId")})
        print("SAVE: independent server readback confirmed >401", flush=True)
        slide.click()
        expect(host).to_contain_text(">401")
        page.reload(wait_until="domcontentloaded")
        expect(slide).to_be_visible(timeout=30_000)
        slide.click()
        expect(host).to_contain_text(">401", timeout=30_000)
        assert "&gt;" not in host.inner_text()
        reread = _persisted_text_item(get_presentation_json(api_client, content_auth_token, copy_id), live_text_id)
        assert _tree_contains_text(reread["value"], ">401") and not reread.get("parentId")
        result["checks"].append({"phase": "reopen", "text": host.inner_text()})
        result.update(status="PASS", console_errors=console, failed_requests=failures)
        page.screenshot(path=str(evidence_dir / "ungroup-reopened.png"))
        print("REOPEN: original text 9141 retains >401", flush=True)
    except Exception as error:
        result.update(status="FAIL", error_type=type(error).__name__, error=str(error)[:1600])
        (evidence_dir / "ungroup-last-ui.txt").write_text(page.locator("body").inner_text())
        (evidence_dir / "ungroup-last-dom.html").write_text(page.locator("#editorLayer").evaluate("n=>n.outerHTML"))
        page.screenshot(path=str(evidence_dir / "ungroup-failure.png"))
        raise
    finally:
        page.goto("about:blank")
        if copy_id is not None:
            delete_presentation(api_client, content_auth_token, copy_id)
            result["cleanup"] = "deleted_own_copy"
        (evidence_dir / "ungroup-edit-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
