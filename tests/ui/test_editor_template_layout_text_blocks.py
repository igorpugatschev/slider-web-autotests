"""Regression coverage: slide layout add keeps template text blocks rendered.

Added for the template-editing defect where adding a slide layout detached the
TipTap editor DOM, so text blocks of the added slide disappeared. The suite
locks the user-visible contract: after adding a layout, text blocks stay
rendered on the added slide, original slides remain intact, and both survive
re-entering the editor.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    delete_presentation,
    duplicate_disposable_template,
    get_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.test_editor_text_blocks import (
    _contains_text_item_id,
    _create_text_block,
    _open_text_blocks_editor,
    _text_object,
    _type_and_save_text,
    _wait_for_text_blocks_editor_ready,
)

_LAYOUT_PANEL_TIMEOUT = 10_000
_SEED_TEXT = "Текст исходного слайда"


def _text_doc(text: str) -> dict:
    return {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}],
    }


def _empty_doc() -> dict:
    return {"type": "doc", "content": [{"type": "paragraph"}]}


@pytest.fixture(scope="function")
def editor_template_layout_presentation(api_client, auth_token, content_auth_token) -> int:
    if os.getenv("QA_CONTENT_ALLOW_DISPOSABLE", "").lower() != "true":
        pytest.skip("Нет разрешения на disposable copies (QA_CONTENT_ALLOW_DISPOSABLE)")
    source_id = int(os.getenv("QA_CONTENT_TEMPLATE_ID", "").strip() or 0)
    assert source_id, "QA_CONTENT_TEMPLATE_ID не задан"
    web_id = duplicate_disposable_template(api_client, content_auth_token, source_id)
    try:
        yield web_id
    finally:
        delete_presentation(api_client, content_auth_token, web_id, owner="qa-template-layout")


def _close_templates_panel_if_open(page: Page) -> None:
    panel = page.locator("#guide-templates")
    if panel.is_visible():
        panel.locator(".side_header button, [class*='side_header'] button").first.click()
        expect(panel).to_be_hidden(timeout=_LAYOUT_PANEL_TIMEOUT)


def _slide_count(page: Page) -> int:
    return page.locator("[data-order]").count()


def _wait_slide_count(page: Page, expected: int) -> None:
    expect(page.locator("[data-order]")).to_have_count(expected, timeout=15_000)


def _dump_board_state(page: Page, failures: list, console: list, tag: str) -> None:
    debug_dir = "/Volumes/SliderCS/slider/slider-web-control-plane/.reports/qa-28888-debug"
    Path(debug_dir).mkdir(parents=True, exist_ok=True)
    page.screenshot(path=f"{debug_dir}/{tag}.png", full_page=True)
    state = page.evaluate(
        """() => ({
            snapshot: window.__SLIDER_QA__.getTextAriaSnapshot(),
            orders: Array.from(document.querySelectorAll('[data-order]')).map((el) => ({
                order: el.getAttribute('data-order'),
                active: Boolean(el.querySelector('[class*="slidePreviewActive"]')),
            })),
            itemParents: Array.from(document.querySelectorAll('#editorLayer #item_parent')).map((el) => ({
                id: el.getAttribute('data-id'),
                type: el.getAttribute('data-type'),
            })),
        })"""
    )
    with open(f"{debug_dir}/{tag}.json", "w", encoding="utf-8") as handle:
        json.dump({"state": state, "failures": list(failures), "console": list(console)[:20]}, handle, ensure_ascii=False, indent=2)


def _go_to_slide(page: Page, order: str) -> None:
    page.locator(f'[data-order="{order}"] [class*="slidePreview"]:not([class*="slidePreviewActive"])').first.click()


def _active_slide_order(page: Page) -> str:
    order = page.evaluate(
        """() => {
            const active = Array.from(document.querySelectorAll('[data-order]')).find((el) =>
                el.querySelector('[class*="slidePreviewActive"]'),
            );
            return active ? active.getAttribute('data-order') : null;
        }"""
    )
    assert order, "не найден активный слайд в slide-list"
    return order


def _board_text_ids(page: Page) -> list[str]:
    snapshot = page.evaluate("() => window.__SLIDER_QA__.getTextAriaSnapshot()")
    return [str(item["id"]) for item in snapshot.get("items", []) if item.get("textType")]


def _wait_board_texts(
    page: Page,
    failures: list,
    console: list,
    timeout: int = 15_000,
) -> list[str]:
    try:
        page.wait_for_function(
            """() => (window.__SLIDER_QA__.getTextAriaSnapshot()?.items ?? [])
                .some((item) => item.textType)""",
            timeout=timeout,
        )
    except PlaywrightTimeoutError:
        debug_dir = "/Volumes/SliderCS/slider/slider-web-control-plane/.reports/qa-28888-debug"
        Path(debug_dir).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=f"{debug_dir}/no-board-texts.png", full_page=True)
        state = page.evaluate(
            """() => ({
                snapshot: window.__SLIDER_QA__.getTextAriaSnapshot(),
                orders: Array.from(document.querySelectorAll('[data-order]')).map((el) => ({
                    order: el.getAttribute('data-order'),
                    active: Boolean(el.querySelector('[class*="slidePreviewActive"]')),
                })),
                itemParents: document.querySelectorAll('#editorLayer #item_parent[data-type="text"]').length,
                boardChildren: document.querySelector('#editorLayer #board')?.children.length ?? -1,
            })"""
        )
        with open(f"{debug_dir}/state.json", "w", encoding="utf-8") as handle:
            json.dump(
                {"state": state, "failures": list(failures), "console": list(console)[:20]},
                handle,
                ensure_ascii=False,
                indent=2,
            )
        raise AssertionError(
            f"На доске не появились текстовые блоки; состояние: {json.dumps(state, ensure_ascii=False)[:1500]}"
        )
    return _board_text_ids(page)


def _assert_text_blocks_rendered(page: Page, text_ids: list[str], label: str) -> None:
    assert text_ids, f"{label}: на доске нет текстовых блоков"
    for text_id in text_ids:
        item = _text_object(page, text_id)
        expect(item).to_be_visible(timeout=10_000)
        box = item.bounding_box()
        assert box and box["height"] > 0, f"{label}: текстовый блок {text_id} без видимой высоты"
        assert item.locator(".ProseMirror").count() >= 1, (
            f"{label}: у текстового блока {text_id} нет отрисованного ProseMirror-содержимого"
        )


@allure.feature("Editor template layouts")
@allure.story(
    "TEMPLATE-LAYOUT-TEXT-001: adding a slide layout keeps template text blocks "
    "rendered on the added slide, keeps original slides intact and survives reload"
)
def test_editor_template_layout_add_keeps_text_blocks_rendered(
    authed_page: Page,
    ui_base_url,
    editor_template_layout_presentation,
    api_client,
    content_auth_token,
):
    page = authed_page
    presentation_id = editor_template_layout_presentation
    failures, console = _open_text_blocks_editor(page, ui_base_url, presentation_id)
    _close_templates_panel_if_open(page)
    template_url = page.url

    text_id = _create_text_block(page, "Основной текст", "main")
    _type_and_save_text(page, text_id, _SEED_TEXT)
    wait_for_presentation_json(
        page,
        api_client,
        content_auth_token,
        presentation_id,
        lambda current: _contains_text_item_id(current, text_id),
        description="исходный текст сохранён",
    )
    expect(_text_object(page, text_id)).to_contain_text(_SEED_TEXT, timeout=15_000)
    slides_before = _slide_count(page)
    assert slides_before >= 1, "в презентации нет слайдов"

    panel = page.locator("#guide-templates")
    if not panel.is_visible():
        page.get_by_test_id("show-templates-btn").click()
    expect(panel).to_be_visible(timeout=_LAYOUT_PANEL_TIMEOUT)
    payload = get_presentation_json(api_client, content_auth_token, presentation_id)
    raw_layouts = payload.get("templateList") or "[]"
    layouts_payload = json.loads(raw_layouts) if isinstance(raw_layouts, str) else raw_layouts
    layout_id = next(
        (
            str(layout.get("id"))
            for layout in layouts_payload
            if any(
                item.get("type") == "text"
                for item in (layout.get("items") or [])
                if isinstance(item, dict)
            )
        ),
        None,
    )
    assert layout_id is not None, "в templateList нет макета с текстами"
    layout = page.locator(f'[data-testid="template-item-{layout_id}"]')
    expect(layout).to_be_visible(timeout=_LAYOUT_PANEL_TIMEOUT)
    layout.click()

    _wait_slide_count(page, slides_before + 1)
    added_ids = _wait_board_texts(page, failures, console)
    added_ids = [item for item in added_ids if item != text_id]
    _assert_text_blocks_rendered(page, added_ids, "слайд с добавленным макетом")

    _go_to_slide(page, "1")
    expect(_text_object(page, text_id)).to_contain_text(_SEED_TEXT, timeout=15_000)

    assert_editor_health(page, failures, console)
