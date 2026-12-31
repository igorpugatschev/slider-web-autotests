"""Product verticals for object AI instructions in Editor template mode."""

from __future__ import annotations

import os
from uuid import uuid4

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    get_presentation_json,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.helpers.actionable_locator import resolve_actionable


TRIGGER_LABEL = "Комментарий для ИИ объекта"
TEXTAREA_LABEL = "Текст комментария для ИИ объекта"


def _all_items(payload: dict) -> list[dict]:
    return [
        item
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
    ]


def _item(payload: dict, item_id: int) -> dict | None:
    return next(
        (item for item in _all_items(payload) if int(item.get("id", -1)) == item_id),
        None,
    )


def _open_and_select(
    page: Page,
    ui_base_url: str,
    presentation_id: int,
    *,
    item_id: int,
    item_type: str,
    template_mode: bool,
) -> None:
    route = "edit_web_template" if template_mode else "edit_pres"
    open_editor(
        page,
        f"{ui_base_url}/dashboard/{route}?presentation_id={presentation_id}",
    )
    item = page.locator(
        f'#editorLayer #item_parent[data-id="{item_id}"][data-type="{item_type}"]'
    )
    expect(item).to_be_visible(timeout=15_000)
    item.click()


def _click_instruction_trigger(page: Page) -> None:
    trigger = resolve_actionable(
        page.get_by_role("button", name=TRIGGER_LABEL),
        description=TRIGGER_LABEL,
    )
    trigger.click()


def _open_instruction(page: Page):
    _click_instruction_trigger(page)
    textarea = page.get_by_role("textbox", name=TEXTAREA_LABEL)
    expect(textarea).to_be_visible(timeout=5_000)
    return textarea


@allure.feature("Editor templates")
@allure.story("Object AI instruction persists after Enter and reload")
@pytest.mark.parametrize("item_type", ["text", "image"])
def test_template_object_ai_instruction_persists(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
    item_type: str,
):
    template_id = content_disposable_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    selected = next(
        (item for item in _all_items(payload) if item.get("type") == item_type),
        None,
    )
    assert selected, f"Disposable-шаблон не содержит {item_type}-объект"
    selected["aiInstruction"] = ""
    item_id = int(selected["id"])
    set_presentation_json(api_client, content_auth_token, template_id, payload)

    _open_and_select(
        content_authed_page,
        ui_base_url,
        template_id,
        item_id=item_id,
        item_type=item_type,
        template_mode=True,
    )
    textarea = _open_instruction(content_authed_page)
    instruction = f"QA instruction {item_type} {uuid4().hex[:8]}"
    textarea.fill(instruction)
    textarea.press("Enter")

    wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: (_item(current, item_id) or {}).get("aiInstruction")
        == instruction,
        description=f"{item_type} AI instruction persisted",
        timeout_ms=20_000,
    )

    content_authed_page.reload(wait_until="commit")
    _open_and_select(
        content_authed_page,
        ui_base_url,
        template_id,
        item_id=item_id,
        item_type=item_type,
        template_mode=True,
    )
    _click_instruction_trigger(content_authed_page)
    expect(content_authed_page.get_by_text(instruction, exact=True)).to_be_visible()
    assert (_item(
        get_presentation_json(api_client, content_auth_token, template_id),
        item_id,
    ) or {}).get("aiInstruction") == instruction


@allure.feature("Editor templates")
@allure.story("Shift+Enter keeps newline and input enforces 2048 characters")
def test_template_object_ai_instruction_newline_and_boundary(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
):
    template_id = content_disposable_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    selected = next(
        (item for item in _all_items(payload) if item.get("type") == "text"),
        None,
    )
    assert selected, "Disposable-шаблон не содержит text-объект"
    selected["aiInstruction"] = ""
    item_id = int(selected["id"])
    set_presentation_json(api_client, content_auth_token, template_id, payload)

    _open_and_select(
        content_authed_page,
        ui_base_url,
        template_id,
        item_id=item_id,
        item_type="text",
        template_mode=True,
    )
    textarea = _open_instruction(content_authed_page)
    assert _required_int(textarea.get_attribute("maxlength")) == 2048
    textarea.fill("A" * 2049)
    assert len(textarea.input_value()) == 2048

    textarea.fill("Первая строка")
    textarea.press("Shift+Enter")
    textarea.type("Вторая строка")
    expected = "Первая строка\nВторая строка"
    assert textarea.input_value() == expected
    textarea.press("Enter")

    persisted = wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: (_item(current, item_id) or {}).get("aiInstruction")
        == expected,
        description="multiline AI instruction persisted",
        timeout_ms=20_000,
    )
    assert (_item(persisted, item_id) or {}).get("aiInstruction") == expected


@allure.feature("Editor templates")
@allure.story("Object AI instruction control is absent outside template mode")
def test_object_ai_instruction_is_hidden_in_regular_presentation(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_presentation: int,
):
    source_template_id = int(os.environ["QA_CONTENT_TEMPLATE_ID"])
    payload = get_presentation_json(
        api_client,
        content_auth_token,
        source_template_id,
    )
    selected = next(
        (item for item in _all_items(payload) if item.get("type") == "text"),
        None,
    )
    assert selected, "Configured template не содержит text-объект"
    payload["isTemplate"] = False
    selected["aiInstruction"] = "Скрытый QA context"
    item_id = int(selected["id"])
    set_presentation_json(
        api_client,
        content_auth_token,
        content_disposable_presentation,
        payload,
    )

    _open_and_select(
        content_authed_page,
        ui_base_url,
        content_disposable_presentation,
        item_id=item_id,
        item_type="text",
        template_mode=False,
    )

    expect(
        content_authed_page.get_by_role("button", name=TRIGGER_LABEL)
    ).to_have_count(0)
    expect(content_authed_page.get_by_text("Скрытый QA context", exact=True)).to_have_count(
        0
    )


def _required_int(value: str | None) -> int:
    assert value is not None
    return int(value)
