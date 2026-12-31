"""29188: цепочки недоступны внутри смарт-объекта шаблона.

Проверяемый пользовательский путь: редактор шаблонов, собственный шаблон,
два текстовых элемента → «Создать Смарт-объект» → двойной клик по элементу
внутри смарт-блока. Ожидается: редактор не падает, кнопка добавления связи
внутри смарт-объекта отсутствует.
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


def _item_locator(page: Page, item_id: int):
    return page.locator(
        f'#editorLayer #item_parent[data-id="{item_id}"][data-inboard="1"]'
    )


@allure.feature("Editor templates")
@allure.story("29188 связи внутри смарт-блока")
@pytest.mark.ui
def test_smart_block_hides_chain_control_and_does_not_crash(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
) -> None:
    template_id = content_disposable_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    text_items = [item for item in _all_items(payload) if item.get("type") == "text"][:2]
    assert len(text_items) == 2, "BLOCKED_TEST_PRECONDITION: в шаблоне нет двух текстовых элементов"

    slide = payload["slides"][0]
    for index, item in enumerate(text_items):
        item.update(
            {
                "slideId": slide["id"],
                "left": 200 + index * 420,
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
    failures, console = open_editor(
        content_authed_page,
        f"{ui_base_url}/dashboard/edit_web_template?presentation_id={template_id}",
    )

    first = _item_locator(content_authed_page, first_id)
    second = _item_locator(content_authed_page, second_id)
    expect(first).to_be_visible(timeout=20_000)
    expect(second).to_be_visible(timeout=20_000)
    first.click(position={"x": 6, "y": 6})
    content_authed_page.wait_for_timeout(1_000)
    second.click(position={"x": 6, "y": 6}, modifiers=["Shift"])
    content_authed_page.wait_for_timeout(1_500)

    create_smart = content_authed_page.get_by_role("button", name="Создать Смарт-объект", exact=True)
    expect(create_smart).to_be_visible(timeout=20_000)
    create_smart.click()

    created = wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: _smart_object(current) is not None,
        description="Smart Object persisted after creation",
        timeout_ms=30_000,
    )
    smart = _smart_object(created)
    assert smart is not None, "TEST_PRECONDITION: смарт-объект не зафиксирован в модели"

    inner = _item_locator(content_authed_page, first_id)
    expect(inner).to_be_visible(timeout=20_000)
    inner.dblclick(position={"x": 6, "y": 6}, force=True)
    content_authed_page.wait_for_timeout(1_000)

    # AC1: кнопка добавления связи внутри смарт-объекта отсутствует.
    expect(content_authed_page.get_by_text("Добавить связь", exact=True)).to_have_count(0, timeout=10_000)
    expect(content_authed_page.get_by_text("Связей:", exact=False)).to_have_count(0, timeout=10_000)

    # Редактор не падает: модальное окно непредвиденной ошибки не появляется.
    expect(content_authed_page.get_by_text("Непредвиденная ошибка", exact=False)).to_have_count(0, timeout=10_000)

    assert_editor_health(content_authed_page, failures, console)
