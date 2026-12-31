"""Targeted runtime contract for task 28224: smart-object text width fit.

Оракул выведен из принятого dev-контракта фичи (коммит 9afca5095 ветки
28224-mr1): при включении опции «Ширина текста по содержимому» каждый text-элемент
смарт-объекта сужается до измеренной ширины содержимого, исходная ширина
сохраняется в ``smartRepeatOriginalWidth``, а заданный отступ между объектами
остаётся неизменным. Выключение опции возвращает исходные ширины.
"""

from __future__ import annotations

from typing import Any

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    get_presentation_json,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.helpers.actionable_locator import resolve_actionable


def _all_items(payload: dict) -> list[dict]:
    return [item for slide in payload.get("slides", []) for item in slide.get("items", [])]


def _smart_object(payload: dict) -> dict | None:
    return next(
        (
            item
            for item in _all_items(payload)
            if isinstance(item.get("smartRepeat"), dict) and item["smartRepeat"].get("version") == 1
        ),
        None,
    )


def _walk(node: Any):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _text_geometry(payload: dict, item_id: int) -> dict:
    for node in _walk(payload):
        if node.get("type") == "text" and int(node.get("id", -1)) == item_id:
            return {
                "left": float(node["left"]),
                "width": float(node["width"]),
                "original_width": node.get("smartRepeatOriginalWidth"),
            }
    raise AssertionError(f"text item {item_id} отсутствует в payload")


def _open_template(page: Page, ui_base_url: str, template_id: int):
    return open_editor(
        page,
        f"{ui_base_url}/dashboard/edit_web_template?presentation_id={template_id}",
    )


def _fit_switch(page: Page):
    page.locator("[data-qa='smart-repeat-layout-button']").first.click()
    return resolve_actionable(
        page.locator("[data-qa='smart-repeat-fit-text-width']").first,
        description="Ширина текста по содержимому",
    )


@allure.feature("Editor templates")
@allure.story("ширина текста смарт-объекта по содержимому")
@pytest.mark.ui
def test_smart_object_fit_text_width_matches_content_and_keeps_gap(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
) -> None:
    template_id = content_disposable_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    text_items = [item for item in _all_items(payload) if item.get("type") == "text"][:2]
    assert len(text_items) == 2, "Disposable-шаблон не содержит два text-объекта"

    for item in text_items:
        item["value"] = [{"type": "paragraph", "content": [{"type": "text", "text": "Кот"}]}]

    slide = payload["slides"][0]
    for index, item in enumerate(text_items):
        item.update(
            {
                "slideId": slide["id"],
                "left": 240 + index * 420,
                "top": 260,
                "width": 280,
                "height": 120,
                "groupId": None,
                "parentId": None,
                "zIndex": index + 1,
            }
        )
    slide["items"] = text_items
    slide["itemCount"] = len(text_items)
    slide["maxLayer"] = len(text_items)
    payload["slides"] = [slide]
    payload["isTemplate"] = True
    set_presentation_json(api_client, content_auth_token, template_id, payload)

    first_id, second_id = (int(item["id"]) for item in text_items)
    failures, console = _open_template(content_authed_page, ui_base_url, template_id)

    locators = [
        content_authed_page.locator(
            f'#editorLayer #item_parent[data-id="{int(item["id"])}"][data-type="text"]'
        )
        for item in text_items
    ]
    for locator in locators:
        expect(locator).to_be_visible(timeout=15_000)
    locators[0].click()
    locators[1].click(modifiers=["Shift"])

    resolve_actionable(
        content_authed_page.get_by_role("button", name="Создать Смарт-объект"),
        description="Создать Смарт-объект",
    ).click()

    created = wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: _smart_object(current) is not None,
        description="Smart Object persisted after creation",
        timeout_ms=20_000,
    )
    baseline = {item_id: _text_geometry(created, item_id) for item_id in (first_id, second_id)}
    gap_before = baseline[second_id]["left"] - (baseline[first_id]["left"] + baseline[first_id]["width"])

    switch = _fit_switch(content_authed_page)
    expect(switch).to_be_visible(timeout=10_000)
    assert switch.get_attribute("role") == "switch"
    assert switch.get_attribute("aria-checked") == "false"
    with allure.step("Включить «Ширина текста по содержимому»"):
        switch.click()

    fitted = wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: bool((_smart_object(current) or {}).get("smartRepeat", {}).get("fitTextWidth")),
        description="fitTextWidth persisted",
        timeout_ms=20_000,
    )
    smart_object = _smart_object(fitted)
    assert smart_object is not None
    assert smart_object["smartRepeat"]["fitTextWidth"] is True

    after = {item_id: _text_geometry(fitted, item_id) for item_id in (first_id, second_id)}
    for item_id in (first_id, second_id):
        assert after[item_id]["original_width"] == pytest.approx(
            baseline[item_id]["width"], abs=0.5
        ), "исходная ширина должна сохраняться в smartRepeatOriginalWidth"
        assert after[item_id]["width"] < baseline[item_id]["width"], (
            "ширина текста должна сузиться до содержимого"
        )
        assert after[item_id]["width"] <= after[item_id]["original_width"] + 0.5

    gap_after = after[second_id]["left"] - (after[first_id]["left"] + after[first_id]["width"])
    assert gap_after == pytest.approx(gap_before, abs=2.0), "отступ между объектами должен сохраниться"

    with allure.step("Выключить опцию — ширины возвращаются"):
        switch = _fit_switch(content_authed_page)
        expect(switch).to_have_attribute("aria-checked", "true", timeout=10_000)
        switch.click()

    restored = wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: not bool((_smart_object(current) or {}).get("smartRepeat", {}).get("fitTextWidth")),
        description="fitTextWidth removed",
        timeout_ms=20_000,
    )
    restored_geometry = {
        item_id: _text_geometry(restored, item_id) for item_id in (first_id, second_id)
    }
    for item_id in (first_id, second_id):
        assert restored_geometry[item_id]["width"] == pytest.approx(
            baseline[item_id]["width"], abs=0.5
        ), "исходная ширина должна восстановиться"
        assert restored_geometry[item_id]["original_width"] is None

    content_authed_page.reload(wait_until="commit")
    expect(content_authed_page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
    reloaded = get_presentation_json(api_client, content_auth_token, template_id)
    assert _smart_object(reloaded) is not None

    assert_editor_health(content_authed_page, failures, console)
