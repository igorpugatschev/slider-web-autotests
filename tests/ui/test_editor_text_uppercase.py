"""28438: верхний регистр блока по требованиям Wiki/Bitrix.

Проверяются переключение, неизменность исходного текста и восстановление
после открытия. isUppercase/CSS — технические наблюдения, не источник требований.
Сценарий не заменяет проверки фрагментов, глобального стиля и генерации.
"""

from __future__ import annotations

import os
import json
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    duplicate_disposable_template,
    delete_presentation,
    get_presentation_json,
    open_editor,
    set_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.helpers.actionable_locator import resolve_actionable
from utils.test_layer_contracts import ExpectedStageDefect


class UppercaseGenerationDefect(ExpectedStageDefect):
    """Подтверждённая потеря uppercase целого блока при генерации."""


class UppercaseOnLabelDefect(ExpectedStageDefect):
    """Подтверждённый неверный цвет подписи включённого переключателя."""


@pytest.fixture
def uppercase_owned_template(api_client, content_auth_token):
    if os.getenv("QA_CONTENT_ALLOW_DISPOSABLE", "").lower() != "true":
        pytest.skip("Нет разрешения на disposable copies")
    source_id = int(os.environ["QA_CONTENT_TEMPLATE_ID"])
    before = get_presentation_json(api_client, content_auth_token, source_id)
    template_id = duplicate_disposable_template(api_client, content_auth_token, source_id)
    assert template_id != source_id, "Duplicate вернул исходный ID: изменение и удаление запрещены"
    try:
        yield template_id
    finally:
        delete_presentation(api_client, content_auth_token, template_id, owner="qa-28438-uppercase")
        from tests.ui.editor_regression_helpers import presentation_is_absent
        assert presentation_is_absent(api_client, content_auth_token, template_id), "Копия не удалена"
        after = get_presentation_json(api_client, content_auth_token, source_id)
        assert after == before, "Исходный шаблон изменился во время проверки"


def _all_items(payload: dict) -> list[dict]:
    return [item for slide in payload.get("slides", []) for item in slide.get("items", [])]


def _text_item(payload: dict, item_id: int) -> dict:
    for item in _all_items(payload):
        if item.get("type") == "text" and int(item.get("id", -1)) == item_id:
            return item
    raise AssertionError(f"text item {item_id} отсутствует в payload")


def _open_template(page: Page, ui_base_url: str, template_id: int):
    return open_editor(
        page,
        f"{ui_base_url}/dashboard/edit_web_template?presentation_id={template_id}",
    )


def _item_locator(page: Page, item_id: int):
    return page.locator(
        f'#editorLayer #item_parent[data-id="{item_id}"][data-type="text"]'
    )


def _item_text_transform(page: Page, item_id: int) -> str | None:
    return page.evaluate(
        """(itemId) => {
            const el = document.querySelector(`#editorLayer #item_parent[data-id="${itemId}"][data-type="text"]`);
            if (!el) return null;
            const nodes = [el, ...el.querySelectorAll('*')];
            for (const node of nodes) {
                const value = getComputedStyle(node).textTransform;
                if (value && value !== 'none') return value;
            }
            return null;
        }""",
        item_id,
    )


def _open_item_side_menu(page: Page) -> None:
    button = page.locator('[aria-label="Text toolbar"] [class*="right_button"]').first
    expect(button).to_be_visible(timeout=10_000)
    resolve_actionable(button, description="Открыть панель текстового блока").click()
    expect(
        page.locator('[class*="side_edit_menu"]').filter(has_text="Дополнительные опции").first
    ).to_be_visible(timeout=10_000)


def _item_panel(page: Page):
    return (
        page.locator('[class*="side_edit_menu"]')
        .filter(has_text="Дополнительные опции")
        .filter(has_not_text="Lorem")
        .first
    )


def _expand_additional_options(page: Page) -> None:
    panel = _item_panel(page)
    for _ in range(3):
        if panel.get_by_text("Верхний регистр", exact=True).count() > 0:
            return
        button = panel.locator('div[class*="dropdown"] button').first
        expect(button).to_be_attached(timeout=10_000)
        resolve_actionable(button, description="Дополнительные опции").click()
        page.wait_for_timeout(1_000)
    expect(panel.get_by_text("Верхний регистр", exact=True).first).to_be_visible(timeout=10_000)


def _uppercase_toggle(page: Page):
    panel = _item_panel(page)
    label = panel.get_by_text("Верхний регистр", exact=True).first
    expect(label).to_be_visible(timeout=10_000)
    direct = panel.locator('button[aria-label="Uppercase toggle"]')
    candidate = direct.first if direct.count() > 0 else label.locator("xpath=preceding-sibling::button[1]")
    return resolve_actionable(candidate, description="Верхний регистр")


@allure.feature("Editor templates")
@allure.story("верхний регистр текстового блока")
@pytest.mark.ui
@pytest.mark.parametrize("source_text", [
    pytest.param("продажи", id="cyrillic"),
    pytest.param("Sales", id="latin"),
    pytest.param("Привет Sales №1 — 2026", id="mixed"),
    pytest.param("я", id="single-letter-boundary"),
    pytest.param("ПРОДАЖИ SALES", id="already-uppercase"),
    pytest.param("2026 №1 — !?", id="noncase-negative"),
])
def test_text_uppercase_toggle_persists_in_item(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    uppercase_owned_template: int,
    source_text: str,
) -> None:
    template_id = uppercase_owned_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    text_items = [item for item in _all_items(payload) if item.get("type") == "text"][:1]
    assert len(text_items) == 1, "Disposable-шаблон не содержит text-объект"

    item = text_items[0]
    item["value"] = [{"type": "paragraph", "content": [{"type": "text", "text": source_text}]}]
    original_value = json.loads(json.dumps(item["value"]))
    item["isUppercase"] = False

    slide = payload["slides"][0]
    item.update({"slideId": slide["id"], "left": 240, "top": 260, "width": 420, "height": 120})
    slide["items"] = [item]
    slide["itemCount"] = 1
    slide["maxLayer"] = 1
    payload["slides"] = [slide]
    payload["isTemplate"] = True
    set_presentation_json(api_client, content_auth_token, template_id, payload)

    item_id = int(item["id"])
    failures, console = _open_template(content_authed_page, ui_base_url, template_id)
    locator = _item_locator(content_authed_page, item_id)
    expect(locator).to_be_visible(timeout=15_000)
    locator.click()

    _open_item_side_menu(content_authed_page)
    _expand_additional_options(content_authed_page)

    panel_text = _item_panel(content_authed_page).inner_text()
    assert "Верхний регистр" in panel_text, f"опция отсутствует в панели: {panel_text!r}"

    toggle = _uppercase_toggle(content_authed_page)
    expect(toggle).to_be_visible(timeout=10_000)
    assert toggle.get_attribute("aria-pressed") == "false"
    assert _item_text_transform(content_authed_page, item_id) is None

    with allure.step("Включить «Верхний регистр»"):
        toggle.click()

    persisted = wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: _text_item(current, item_id).get("isUppercase") is True,
        description="isUppercase=true сохранён",
        timeout_ms=20_000,
    )
    assert _text_item(persisted, item_id)["isUppercase"] is True
    assert _item_text_transform(content_authed_page, item_id) == "uppercase"
    assert _uppercase_toggle(content_authed_page).get_attribute("aria-pressed") == "true"

    assert _text_item(persisted, item_id)["value"] == original_value
    failures2, console2 = _open_template(content_authed_page, ui_base_url, template_id)
    expect(locator).to_be_visible(timeout=15000)
    assert _item_text_transform(content_authed_page, item_id) == "uppercase"
    locator.click()
    _open_item_side_menu(content_authed_page)
    _expand_additional_options(content_authed_page)
    assert _uppercase_toggle(content_authed_page).get_attribute("aria-pressed") == "true"
    reloaded = get_presentation_json(api_client, content_auth_token, template_id)
    assert _text_item(reloaded, item_id)["isUppercase"] is True

    with allure.step("Выключить «Верхний регистр»"):
        _expand_additional_options(content_authed_page)
        _uppercase_toggle(content_authed_page).click()

    wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: _text_item(current, item_id).get("isUppercase") is False,
        description="isUppercase=false сохранён",
        timeout_ms=20_000,
    )
    assert _item_text_transform(content_authed_page, item_id) is None

    final = get_presentation_json(api_client, content_auth_token, template_id)
    assert _text_item(final, item_id)["value"] == original_value
    assert_editor_health(content_authed_page, failures, console)
    assert_editor_health(content_authed_page, failures2, console2)


def _marked_characters(value):
    result = []
    def visit(node):
        if isinstance(node, list):
            for child in node:
                visit(child)
        elif isinstance(node, dict):
            if node.get("type") == "text":
                marked = any(mark.get("type") == "uppercase" for mark in node.get("marks", []))
                result.extend((char, marked) for char in node.get("text", ""))
            visit(node.get("content", []))
    visit(value)
    return result


@pytest.mark.ui
@pytest.mark.parametrize("start,length,insertion_override", [(0,1,None),(2,2,None),(5,1,None),(0,5,None),(1,5,None),(2,2,2),(2,2,4)],
                         ids=["first-character","inner-fragment","last-character","all-except-last","all-except-first","left-boundary","right-boundary"])
def test_partial_uppercase_scope_and_history(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template, start, length, insertion_override,
):
    from tests.ui.test_editor_format_painter import _select_text_range
    from tests.ui.test_editor_text_blocks import _click_history_button
    page = content_authed_page
    template_id = uppercase_owned_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    item = next(item for item in _all_items(payload) if item.get("type") == "text")
    source = "абCdёж"
    item["value"] = [{"type": "paragraph", "content": [{"type": "text", "text": source}]}]
    item["isUppercase"] = False
    slide = payload["slides"][0]
    item.update({"slideId": slide["id"], "left": 240, "top": 260, "width": 420, "height": 120})
    slide.update({"items": [item], "itemCount": 1, "maxLayer": 1})
    payload["slides"] = [slide]
    set_presentation_json(api_client, content_auth_token, template_id, payload)
    item_id = int(item["id"])
    _open_template(page, ui_base_url, template_id)
    _item_locator(page, item_id).click()
    _open_item_side_menu(page)
    _expand_additional_options(page)
    page.locator(f'[data-yandex-hover-shield="{item_id}"]').dblclick()
    _select_text_range(page, item_id, start=start, length=length)
    assert page.evaluate("window.getSelection().toString()") == source[start:start+length]
    _uppercase_toggle(page).click()
    expected = [(char, start <= index < start + length) for index, char in enumerate(source)]
    def matches(current, target):
        return _marked_characters(_text_item(current, item_id).get("value")) == target
    wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: matches(current, expected), description="Только выбранные символы uppercase", timeout_ms=20000)
    assert _item_text_transform(page, item_id) == "uppercase"
    _click_history_button(page, "Undo action")
    wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: matches(current, [(char, False) for char in source]),
        description="Undo восстановил исходные символы и форматирование", timeout_ms=20000)
    _click_history_button(page, "Redo action")
    wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: matches(current, expected), description="Redo восстановил точный фрагмент", timeout_ms=20000)
    _open_template(page, ui_base_url, template_id)
    assert _item_text_transform(page, item_id) == "uppercase"
    _item_locator(page, item_id).click()
    _open_item_side_menu(page)
    _expand_additional_options(page)
    assert _uppercase_toggle(page).get_attribute("aria-pressed") == "false", "Смешанный блок должен показывать off"
    restored = get_presentation_json(api_client, content_auth_token, template_id)
    assert matches(restored, expected)
    assert _rendered_character_case(page, item_id) == [[char, upper] for char, upper in expected]
    insertion = min(start + 1, len(source)) if insertion_override is None else insertion_override
    page.locator(f'[data-yandex-hover-shield="{item_id}"]').dblclick()
    _select_text_range(page, item_id, start=insertion, length=0)
    page.keyboard.insert_text('Q')
    def prior_marks_preserved(current):
        chars = _marked_characters(_text_item(current, item_id)['value'])
        return len(chars) == len(source) + 1 and chars[insertion][0] == 'Q' and chars[:insertion] + chars[insertion+1:] == expected
    wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        prior_marks_preserved, description='Новый символ не изменил старые uppercase участки', timeout_ms=20000)
    _open_template(page, ui_base_url, template_id)
    assert prior_marks_preserved(get_presentation_json(api_client, content_auth_token, template_id))


@pytest.mark.ui
@pytest.mark.parametrize("style_label,text_type", [("Основной текст", "main"), ("Заголовок", "title")])
def test_global_uppercase_main_existing_and_future(
    content_authed_page, ui_base_url, api_client, content_auth_token, uppercase_owned_template, style_label, text_type,
):
    from tests.ui.test_editor_custom_fonts import _select_style
    from tests.ui.test_editor_text_blocks import _create_text_block
    page = content_authed_page
    template_id = uppercase_owned_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    item = next(item for item in _all_items(payload) if item.get("type") == "text")
    item["value"] = [{"type": "paragraph", "content": [{"type": "text", "text": "Исходный Sales"}]}]
    item.pop("isUppercase", None)
    item["textType"] = text_type
    slide = payload["slides"][0]
    item.update({"slideId": slide["id"], "left": 240, "top": 260, "width": 420, "height": 120})
    slide.update({"items": [item], "itemCount": 1, "maxLayer": 1})
    payload["slides"] = [slide]
    payload.setdefault("fonts", {}).setdefault(text_type, {})["isUppercase"] = False
    set_presentation_json(api_client, content_auth_token, template_id, payload)
    item_id = int(item["id"])
    _open_template(page, ui_base_url, template_id)
    page.locator('[data-modal-type="settings"]').click()
    page.mouse.move(5, 5)
    page.get_by_text('Настройки стиля', exact=True).filter(visible=True).click()
    settings = page.locator('.setting-page')
    expect(settings).to_be_visible(timeout=20000)
    _select_style(page, style_label)
    menu = settings.locator('.menu-section-setting-page')
    toggle = menu.get_by_role('button', name='Uppercase toggle', exact=True)
    if not toggle.is_visible():
        dropdown = menu.locator('[title="Дополнительные опции"]')
        expect(dropdown).to_have_count(1)
        dropdown.locator(':scope > div:first-child button').click()
    try:
        expect(toggle).to_have_attribute('aria-pressed', 'false')
    except AssertionError:
        allure.attach(settings.aria_snapshot(), 'Глобальный стиль: доступная панель', allure.attachment_type.TEXT)
        allure.attach(page.screenshot(), 'Глобальный стиль: состояние UI', allure.attachment_type.PNG)
        from pathlib import Path
        Path('.reports/28438-global-panel.txt').write_text(settings.aria_snapshot(), encoding='utf-8')
        page.screenshot(path='.reports/28438-global-panel.png')
        raise
    toggle.click()
    settings.get_by_role('button', name='Сохранить', exact=True).click()
    page.get_by_role('button', name='Назад', exact=True).click()
    expect(settings).not_to_be_visible(timeout=20000)
    wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: current.get('fonts', {}).get(text_type, {}).get('isUppercase') is True,
        description='Глобальный uppercase main сохранён', timeout_ms=20000)
    assert _item_text_transform(page, item_id) == 'uppercase'
    new_id = _create_text_block(page, style_label, text_type)
    page.keyboard.type('new Sales')
    page.keyboard.press('Escape')
    assert _item_text_transform(page, int(new_id)) == 'uppercase'
    wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: any(int(i.get('id', -1)) == int(new_id) and ''.join(char for char, _ in _marked_characters(i.get('value'))) == 'new Sales' for i in _all_items(current)),
        description='Новый объект сохранён', timeout_ms=20000)
    _open_template(page, ui_base_url, template_id)
    assert _item_text_transform(page, item_id) == 'uppercase'
    assert _item_text_transform(page, int(new_id)) == 'uppercase'
    restored = get_presentation_json(api_client, content_auth_token, template_id)
    assert ''.join(char for char, _ in _marked_characters(_text_item(restored, item_id)['value'])) == 'Исходный Sales'
    assert ''.join(char for char, _ in _marked_characters(_text_item(restored, int(new_id))['value'])) == 'new Sales'


def _rendered_character_case(page, item_id):
    """Только чтение DOM: реальное оформление каждого текстового символа."""
    return page.locator(f'#editorLayer [role="textbox"][data-text-id="{item_id}"]').first.evaluate(
        """root => {
            const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
            const result = []; let node;
            while ((node = walker.nextNode())) {
                const upper = getComputedStyle(node.parentElement).textTransform === 'uppercase';
                for (const char of node.textContent) result.push([char, upper]);
            }
            return result;
        }"""
    )


def _record_editing_payload(current, operation, position, item_id, expected):
    Path(f'.reports/28438-edit-{operation}-{position}.json').write_text(json.dumps(current,ensure_ascii=False))
    return ''.join(c for c, _ in _marked_characters(_text_item(current,item_id)['value'])) == expected


@pytest.mark.ui
@pytest.mark.parametrize('position', [0, 2, 4], ids=['begin', 'middle', 'end'])
@pytest.mark.parametrize('operation', ['insert', 'replace', 'delete'])
def test_edit_whole_uppercase_preserves_input(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template, position, operation,
):
    page = content_authed_page
    template_id = uppercase_owned_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    item = next(i for i in _all_items(payload) if i.get('type') == 'text')
    source = 'аbЁz'
    item['value'] = [{'type': 'paragraph', 'content': [{'type': 'text', 'text': source}]}]
    item['isUppercase'] = False
    slide = payload['slides'][0]
    item.update({'slideId': slide['id'], 'left': 240, 'top': 260, 'width': 420, 'height': 120})
    slide.update({'items': [item], 'itemCount': 1, 'maxLayer': 1})
    payload['slides'] = [slide]
    set_presentation_json(api_client, content_auth_token, template_id, payload)
    item_id = int(item['id'])
    _open_template(page, ui_base_url, template_id)
    _item_locator(page, item_id).click()
    _open_item_side_menu(page)
    _expand_additional_options(page)
    _uppercase_toggle(page).click()
    wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: _text_item(current, item_id).get('isUppercase') is True,
        description='Включён верхний регистр перед вводом', timeout_ms=20000)
    page.locator(f'[data-yandex-hover-shield="{item_id}"]').dblclick()
    page.keyboard.press('Home')
    for _ in range(position):
        page.keyboard.press('ArrowRight')
    if operation == 'insert':
        page.keyboard.insert_text('яQ')
        expected = source[:position] + 'яQ' + source[position:]
    else:
        target = min(position, len(source) - 1)
        if position == len(source):
            page.keyboard.press('ArrowLeft')
        page.keyboard.press('Shift+ArrowRight')
        if operation == 'replace':
            page.keyboard.insert_text('яQ')
            expected = source[:target] + 'яQ' + source[target + 1:]
        else:
            assert page.evaluate('window.getSelection().toString()') == source[target].upper()
            page.keyboard.press('Backspace')
            expected = source[:target] + source[target + 1:]
    page.locator('#editorLayer').click(position={'x':10,'y':10})
    wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: _record_editing_payload(current, operation, position, item_id, expected),
        description='Введённые символы сохранены без преобразования исходной строки', timeout_ms=20000)
    assert _rendered_character_case(page, item_id) == [[c, True] for c in expected]
    _open_template(page, ui_base_url, template_id)
    assert _rendered_character_case(page, item_id) == [[c, True] for c in expected]
    _item_locator(page, item_id).click()
    _open_item_side_menu(page)
    _expand_additional_options(page)
    _uppercase_toggle(page).click()
    wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: _text_item(current, item_id).get('isUppercase') is False,
        description='Выключение после ввода сохранено', timeout_ms=20000)
    assert _rendered_character_case(page, item_id) == [[c, False] for c in expected]


@pytest.mark.ui
@pytest.mark.parametrize('label,kind', [('Маркированый список', 'list_bullet'), ('Нумерованый список', 'list_number')])
def test_uppercase_list_preserves_structure(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template, label, kind,
):
    from tests.ui.test_editor_text_blocks import _create_text_block
    page = content_authed_page
    template_id = uppercase_owned_template
    _open_template(page, ui_base_url, template_id)
    item_id = int(_create_text_block(page, label, kind))
    page.keyboard.insert_text('Первый Sales')
    page.keyboard.press('Enter')
    page.keyboard.insert_text('Второй ёж')
    page.keyboard.press('Escape')
    before = wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: any(int(i.get('id', -1)) == item_id and 'Второй ёж' in ''.join(c for c, _ in _marked_characters(i.get('value'))) for i in _all_items(current)),
        description='Оба пункта списка сохранены', timeout_ms=20000)
    value = _text_item(before, item_id)['value']
    _open_template(page, ui_base_url, template_id)
    _item_locator(page, item_id).click()
    _open_item_side_menu(page)
    _expand_additional_options(page)
    expect(_uppercase_toggle(page)).to_have_attribute('aria-pressed', 'false')
    _uppercase_toggle(page).click()
    saved = wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: _text_item(current, item_id).get('isUppercase') is True,
        description='Список uppercase сохранён', timeout_ms=20000)
    assert _text_item(saved, item_id)['value'] == value
    _open_template(page, ui_base_url, template_id)
    rendered = _rendered_character_case(page, item_id)
    assert rendered and all(upper for _, upper in rendered)
    assert _text_item(get_presentation_json(api_client, content_auth_token, template_id), item_id)['value'] == value
    _item_locator(page, item_id).click()
    _open_item_side_menu(page)
    _expand_additional_options(page)
    _uppercase_toggle(page).click()
    saved = wait_for_presentation_json(page, api_client, content_auth_token, template_id,
        lambda current: _text_item(current, item_id).get('isUppercase') is False,
        description='Список вернулся к исходному регистру', timeout_ms=20000)
    assert _text_item(saved, item_id)['value'] == value


@pytest.mark.ui
@pytest.mark.parametrize('location', ['editor', 'global'])
def test_uppercase_visual_states(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template, location,
):
    from pathlib import Path
    from tests.ui.test_editor_custom_fonts import _select_style
    page = content_authed_page
    page.set_viewport_size({'width': 1728, 'height': 900})
    template_id = uppercase_owned_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    item = next(i for i in _all_items(payload) if i.get('type') == 'text')
    item['isUppercase'] = False
    payload.setdefault('fonts', {}).setdefault('main', {})['isUppercase'] = False
    set_presentation_json(api_client, content_auth_token, template_id, payload)
    _open_template(page, ui_base_url, template_id)
    if location == 'editor':
        _item_locator(page, int(item['id'])).click()
        _open_item_side_menu(page)
        _expand_additional_options(page)
        panel = _item_panel(page)
        toggle = _uppercase_toggle(page)
    else:
        page.locator('[data-modal-type="settings"]').click()
        page.mouse.move(5, 5)
        page.get_by_text('Настройки стиля', exact=True).filter(visible=True).click()
        panel = page.locator('.setting-page .menu-section-setting-page')
        _select_style(page, 'Основной текст')
        panel.locator('[title="Дополнительные опции"] > div:first-child button').click()
        toggle = panel.get_by_role('button', name='Uppercase toggle', exact=True)
    expect(toggle).to_have_attribute('aria-pressed', 'false')
    samples = {}
    for state in ['off', 'hover', 'on']:
        if state == 'hover':
            toggle.hover()
        elif state == 'on':
            toggle.click()
            expect(toggle).to_have_attribute('aria-pressed', 'true')
            page.mouse.move(5, 5)
        else:
            page.mouse.move(5, 5)
        expected_color = {'off': 'rgba(26, 26, 27, 0.04)', 'hover': 'rgba(0, 91, 255, 0.07)', 'on': 'rgb(0, 91, 255)'}[state]
        # Дождаться завершения CSS-transition без фиксированного sleep.
        try:
            page.wait_for_function("([el,color]) => getComputedStyle(el,'::before').backgroundColor === color", arg=[toggle.element_handle(), expected_color], timeout=3000)
        except Exception:
            pass  # Снять все состояния до общего сравнения.
        samples[state] = toggle.evaluate("""el => {
            const measure = node => {const r=node.getBoundingClientRect(),s=getComputedStyle(node);return {width:r.width,height:r.height,x:r.x,y:r.y,background:s.backgroundColor,radius:s.borderRadius,color:s.color,opacity:s.opacity,font:s.fontFamily,fontSize:s.fontSize,lineHeight:s.lineHeight};};
            const pseudo=getComputedStyle(el,"::before");
            return {button:measure(el),track:{width:parseFloat(pseudo.width),height:parseFloat(pseudo.height),background:pseudo.backgroundColor,radius:pseudo.borderRadius},children:[...el.children].map(measure)};
        }""")
        samples[state]['label'] = panel.get_by_text('Верхний регистр', exact=True).evaluate("""el => {const r=el.getBoundingClientRect(),s=getComputedStyle(el);return {x:r.x,y:r.y,width:r.width,height:r.height,color:s.color,opacity:s.opacity,font:s.fontFamily,fontSize:s.fontSize,lineHeight:s.lineHeight};}""")
        page.screenshot(path=f'.reports/28438-visual-{location}-{state}.png')
    Path(f'.reports/28438-visual-{location}.json').write_text(json.dumps(samples, ensure_ascii=False, indent=2), encoding='utf-8')
    for state, sample in samples.items():
        assert sample['track']['width'] == pytest.approx(64, abs=1), (state, sample)
        assert sample['track']['height'] == pytest.approx(32, abs=1), (state, sample)
        if location == 'editor' or state != 'off':
            assert sample['track']['background'] == {'off':'rgba(26, 26, 27, 0.04)','hover':'rgba(0, 91, 255, 0.07)','on':'rgb(0, 91, 255)'}[state], (state, sample)

    if samples['on']['label']['color'] == 'rgba(26, 26, 27, 0.6)':
        raise UppercaseOnLabelDefect(str(samples['on']['label']))
    assert samples['on']['label']['color'] == 'rgb(26, 26, 27)', samples['on']['label']


@pytest.mark.ui
@pytest.mark.parametrize('mode', ['whole', 'partial'])
def test_generation_uppercase_contract(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template, mode,
):
    import re
    from pathlib import Path
    from urllib.parse import urlparse, parse_qs
    from tests.ui.test_editor_dashboard_ai_layer import _generated_template_text_is_complete
    from tests.ui.editor_regression_helpers import presentation_is_absent
    page = content_authed_page
    template_id = uppercase_owned_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    for item in _all_items(payload):
        if item.get('type') != 'text':
            continue
        item['isUppercase'] = mode == 'whole'
        content = [{'type': 'text', 'text': 'а', 'marks': [{'type': 'uppercase'}]} if mode == 'partial' else {'type': 'text', 'text': 'а'}, {'type': 'text', 'text': 'б Sales'}]
        item['value'] = [{'type': 'paragraph', 'content': content}]
    for font in payload.get('fonts', {}).values():
        if isinstance(font, dict):
            font['isUppercase'] = False
    set_presentation_json(api_client, content_auth_token, template_id, payload)
    _open_template(page, ui_base_url, template_id)
    source_saved = get_presentation_json(api_client, content_auth_token, template_id)
    source_texts = [i for i in _all_items(source_saved) if i.get('type') == 'text']
    assert source_texts and all(i.get('isUppercase') is (mode == 'whole') for i in source_texts)
    if mode == 'whole':
        source_id = int(source_texts[0]['id'])
        _item_locator(page,source_id).click()
        _open_item_side_menu(page)
        _expand_additional_options(page)
        expect(_uppercase_toggle(page)).to_have_attribute('aria-pressed','true')
        source_chars = _rendered_character_case(page,source_id)
        assert source_chars and all(upper for _,upper in source_chars)
    Path(f'.reports/28438-generation-{mode}-source.json').write_text(json.dumps(source_saved,ensure_ascii=False),encoding='utf-8')
    page.screenshot(path=f'.reports/28438-generation-{mode}-source.png')
    generated_id = None
    try:
        page.goto(f'{ui_base_url}/dashboard/presentations', wait_until='domcontentloaded')
        page.wait_for_load_state('networkidle', timeout=20000)
        page.get_by_role('button', name='Создать с ИИ Создать презентацию с помощью ИИ', exact=True).click(timeout=30000)
        iframe = page.locator('iframe[src*="/dashboard/create_ai"]')
        try:
            expect(iframe).to_be_attached(timeout=20000)
        except AssertionError:
            Path(f'.reports/28438-generation-entry-{mode}.txt').write_text(page.locator('body').aria_snapshot(), encoding='utf-8')
            page.screenshot(path=f'.reports/28438-generation-entry-{mode}.png')
            raise
        form = iframe.content_frame
        form.locator('textarea#editContent').fill('Создай два слайда о проверке качества интерфейсов: заголовок и три кратких правила тестирования.')
        form.locator('#guide-create-presentation-picture').get_by_text('Нет', exact=True).click()
        form.locator('#guide-create-presentation-btn').click()
        choose = form.get_by_role('button', name='Выбрать шаблон')
        expect(choose).to_be_visible(timeout=180000)
        choose.click()
        selected = page.locator(f'a[href*="presentation_id={template_id}"]').filter(has_text='Создать презентацию')
        if not selected.is_visible():
            own_tab = page.get_by_text(re.compile(r'^(Мои|Ваши|Личные) шаблоны$'))
            if own_tab.count() == 1:
                own_control = own_tab.locator('xpath=ancestor-or-self::*[self::button or @role="tab" or @role="radio"][1]')
                expect(own_control).to_have_count(1)
                expect(own_control).to_be_enabled(timeout=30000)
                Path(f'.reports/28438-picker-control-{mode}.html').write_text(own_control.evaluate('(e)=>e.outerHTML'))
                if own_control.get_attribute('aria-pressed') != 'true' and own_control.get_attribute('data-state') != 'on':
                    resolve_actionable(own_control, timeout=10000, description='Мои шаблоны').click()
        try:
            expect(selected).to_be_visible(timeout=30000)
        except AssertionError:
            Path(f'.reports/28438-generation-picker-{mode}.txt').write_text(page.locator('body').aria_snapshot(), encoding='utf-8')
            page.screenshot(path=f'.reports/28438-generation-picker-{mode}.png')
            raise AssertionError(f'FIXTURE_SELECTION_BLOCKED: собственный шаблон {template_id} отсутствует в доступном picker')
        href = selected.get_attribute('href') or ''
        assert parse_qs(urlparse(href).query).get('presentation_id') == [str(template_id)]
        selected.click()
        page.wait_for_url(lambda url: urlparse(str(url)).netloc == urlparse(ui_base_url).netloc
            and urlparse(str(url)).path == '/dashboard/edit_pres'
            and parse_qs(urlparse(str(url)).query).get('presentation_id', [str(template_id)])[0] != str(template_id), timeout=180000)
        generated_id = int(parse_qs(urlparse(page.url).query)['presentation_id'][0])
        assert generated_id != template_id
        generated = wait_for_presentation_json(page, api_client, content_auth_token, generated_id,
            _generated_template_text_is_complete, description='Все текстовые блоки результата заполнены', timeout_ms=180000)
        targets = [i for i in _all_items(generated) if i.get('type') == 'text' and i.get('isTextToLorem') != 'original']
        assert targets, 'GENERATION_PRECONDITION: нет заменяемых текстовых блоков'
        assert any(''.join(c for c, _ in _marked_characters(i.get('value'))) != 'аб Sales' for i in targets), 'Генерация не заменила исходный текст'
        receipt = {'source_template': template_id, 'selected_href_path': urlparse(href).path, 'generated_id': generated_id, 'mode': mode, 'target_ids': [i['id'] for i in targets]}
        Path(f'.reports/28438-generation-{mode}.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
        expect(page.locator('#editorLayer')).to_be_visible(timeout=60000)
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#editorLayer')).to_be_visible(timeout=60000)
        persisted = get_presentation_json(api_client, content_auth_token, generated_id)
        Path(f'.reports/28438-generation-{mode}-result.json').write_text(json.dumps(persisted,ensure_ascii=False),encoding='utf-8')
        from tests.ui.test_editor_thinkcell_import import _show_imported_slide
        observations = []
        for slide in persisted['slides']:
            _show_imported_slide(page, slide)
            for item in slide.get('items', []):
                if item.get('type') != 'text' or item.get('isTextToLorem') == 'original':
                    continue
                chars = _rendered_character_case(page, int(item['id']))
                observations.append({'slide_id':slide['id'],'item_id':item['id'],'characters':chars,'isUppercase':item.get('isUppercase')})
            page.screenshot(path=f'.reports/28438-generation-{mode}-slide-{slide["id"]}.png')
        Path(f'.reports/28438-generation-{mode}-render.json').write_text(json.dumps(observations,ensure_ascii=False,indent=2),encoding='utf-8')
        assert observations and all(o['characters'] for o in observations)
        _item_locator(page,int(observations[-1]['item_id'])).click()
        _open_item_side_menu(page)
        _expand_additional_options(page)
        result_control = _uppercase_toggle(page).get_attribute('aria-pressed')
        page.screenshot(path=f'.reports/28438-generation-{mode}-result-control.png')
        assert observations and all(o['characters'] for o in observations)
        assert result_control in {'true', 'false'}, result_control
        if mode == 'whole' and result_control == 'false' and all(not upper for o in observations for _, upper in o['characters']):
            raise UppercaseGenerationDefect(f'Результат генерации показывает OFF: {result_control}')
        assert result_control == ('true' if mode == 'whole' else 'false'), result_control
        assert all(upper == (mode == 'whole') for o in observations for _,upper in o['characters']), observations
        if mode == 'partial':
            assert not any(upper for i in targets for _,upper in _marked_characters(i.get('value')))
    finally:
        if generated_id is not None:
            delete_presentation(api_client, content_auth_token, generated_id, owner='qa-28438-generated')
            assert presentation_is_absent(api_client, content_auth_token, generated_id)


@pytest.mark.ui
def test_multirun_uppercase_isolation_and_history(
    content_authed_page, ui_base_url, api_client, content_auth_token, uppercase_owned_template,
):
    from copy import deepcopy
    from tests.ui.test_editor_text_blocks import _click_history_button
    page = content_authed_page
    template_id = uppercase_owned_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    item = next(i for i in _all_items(payload) if i.get('type') == 'text')
    value = [{'type':'paragraph','content':[{'type':'text','text':'ёж ', 'marks':[{'type':'bold'}]}, {'type':'text','text':'Sales','marks':[{'type':'italic'}]}]}, {'type':'paragraph','content':[{'type':'text','text':' 2026 №1'}]}]
    item.update({'value': deepcopy(value), 'textType':'main', 'isUppercase': False, 'left':240,'top':260,'width':420,'height':180})
    neighbour = deepcopy(item)
    neighbour.update({'id':int(item['id'])+10000,'left':800})
    slide = payload['slides'][0]
    slide.update({'items':[item,neighbour],'itemCount':2,'maxLayer':2})
    payload['slides']=[slide]
    set_presentation_json(api_client, content_auth_token, template_id, payload)
    item_id, other_id = int(item['id']),int(neighbour['id'])
    _open_template(page, ui_base_url, template_id)
    _item_locator(page,item_id).click()
    _open_item_side_menu(page)
    _expand_additional_options(page)
    _uppercase_toggle(page).click()
    def state_matches(current, enabled):
        return _text_item(current,item_id).get('isUppercase') is enabled
    saved = wait_for_presentation_json(page,api_client,content_auth_token,template_id,
        lambda current:state_matches(current,True),description='Составной блок uppercase',timeout_ms=20000)
    assert _text_item(saved,item_id)['value']==value
    assert _text_item(saved,other_id)['value']==value
    assert _text_item(saved,other_id).get('isUppercase') is False
    assert _rendered_character_case(page,item_id) == [[c,True] for c,_ in _marked_characters(value)]
    assert _rendered_character_case(page,other_id) == [[c,False] for c,_ in _marked_characters(value)]
    _click_history_button(page,'Undo action')
    saved = wait_for_presentation_json(page,api_client,content_auth_token,template_id,
        lambda current:state_matches(current,False),description='Undo целого составного блока',timeout_ms=20000)
    assert _text_item(saved,item_id)['value']==value
    _click_history_button(page,'Redo action')
    wait_for_presentation_json(page,api_client,content_auth_token,template_id,
        lambda current:state_matches(current,True),description='Redo целого составного блока',timeout_ms=20000)
    _open_template(page,ui_base_url,template_id)
    saved=get_presentation_json(api_client,content_auth_token,template_id)
    assert _text_item(saved,item_id)['value']==value
    assert _text_item(saved,other_id)['value']==value
    assert _rendered_character_case(page,item_id) == [[c,True] for c,_ in _marked_characters(value)]
    assert _rendered_character_case(page,other_id) == [[c,False] for c,_ in _marked_characters(value)]


@pytest.mark.ui
def test_shape_text_uppercase_persists(
    content_authed_page, ui_base_url, api_client, content_auth_token, uppercase_owned_template,
):
    from tests.ui.editor_content_helpers import click_content_tool, click_first_shape_variant, place_pending_item_on_board, assert_shape_popover_closed
    from tests.ui.test_editor_format_painter import _double_click_item_and_replace
    page=content_authed_page
    template_id=uppercase_owned_template
    payload=get_presentation_json(api_client,content_auth_token,template_id)
    slide=payload['slides'][0]
    slide.update({'items':[],'itemCount':0,'maxLayer':0})
    payload['slides']=[slide]
    set_presentation_json(api_client,content_auth_token,template_id,payload)
    _open_template(page,ui_base_url,template_id)
    click_content_tool(page,'shape')
    click_first_shape_variant(page)
    place_pending_item_on_board(page)
    assert_shape_popover_closed(page)
    shape=page.locator('#editorLayer #item_parent[data-type="shape"]')
    expect(shape).to_have_count(1)
    item_id=int(shape.get_attribute('data-id'))
    selector=f'#editorLayer #item_parent[data-id="{item_id}"][data-type="shape"]'
    _double_click_item_and_replace(page,selector,'Фигура Sales ёж')
    page.locator('#editorLayer').click(position={'x':10,'y':10})
    from pathlib import Path
    def shape_ready(current):
        Path('.reports/28438-shape-persisted.json').write_text(json.dumps(current,ensure_ascii=False),encoding='utf-8')
        return any(int(i.get('id',-1))==item_id and 'Фигура Sales ёж' in json.dumps(i,ensure_ascii=False) for i in _all_items(current))
    before=wait_for_presentation_json(page,api_client,content_auth_token,template_id,
        shape_ready,
        description='Текст фигуры сохранён',timeout_ms=20000)
    original=next(i for i in _all_items(before) if int(i.get('id',-1))==item_id)
    shape.click()
    button=page.locator('#editContent[role="toolbar"]:visible [class*="right_button"]')
    expect(button).to_have_count(1)
    button.click()
    panel=page.locator('[class*="side_edit_menu"]').filter(has_text='Дополнительные опции').first
    toggle=panel.get_by_role('button',name='Uppercase toggle',exact=True)
    if not toggle.is_visible():
        panel.locator('[title="Дополнительные опции"] > div:first-child button').click()
    expect(toggle).to_have_attribute('aria-pressed','false')
    toggle.click()
    def find(current):
        return next(i for i in _all_items(current) if int(i.get('id',-1))==item_id)
    saved=wait_for_presentation_json(page,api_client,content_auth_token,template_id,
        lambda current:find(current).get('isUppercase') is True,description='Фигура uppercase сохранена',timeout_ms=20000)
    for key in ['value','text']:
        assert find(saved).get(key)==original.get(key)
    _open_template(page,ui_base_url,template_id)
    shape=page.locator(selector)
    expect(shape).to_contain_text('Фигура Sales ёж')
    styles=shape.evaluate("""root => {const w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT),out=[];let n;while(n=w.nextNode()){if(n.textContent.trim())out.push({text:n.textContent,upper:getComputedStyle(n.parentElement).textTransform==='uppercase'});}return out;}""")
    assert any('Фигура Sales ёж' in entry['text'] and entry['upper'] for entry in styles),styles
    shape.click()
    page.locator('#editContent[role="toolbar"]:visible [class*="right_button"]').click()
    if not toggle.is_visible():
        panel.locator('[title="Дополнительные опции"] > div:first-child button').click()
    expect(toggle).to_have_attribute('aria-pressed','true')
    toggle.click()
    wait_for_presentation_json(page,api_client,content_auth_token,template_id,
        lambda current:find(current).get('isUppercase') is False,description='Фигура OFF сохранена',timeout_ms=20000)
    _open_template(page,ui_base_url,template_id)
    restored=find(get_presentation_json(api_client,content_auth_token,template_id))
    for key in ['value','text']:
        assert restored.get(key)==original.get(key)
    normal=page.locator(selector).evaluate("""root => {const w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT),out=[];let n;while(n=w.nextNode()){if(n.textContent.trim())out.push({text:n.textContent,upper:getComputedStyle(n.parentElement).textTransform==='uppercase'});}return out;}""")
    matches=[entry for entry in normal if 'Фигура Sales ёж' in entry['text']]
    assert matches and all(not entry['upper'] for entry in matches)


@pytest.mark.ui
def test_uppercase_newline_and_real_clipboard(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template,
):
    page = content_authed_page
    pid = uppercase_owned_template
    payload = get_presentation_json(api_client, content_auth_token, pid)
    item = next(i for i in _all_items(payload) if i.get('type') == 'text')
    item.update(textType='main', isUppercase=False, left=240, top=240, width=500, height=240,
                value=[{'type':'paragraph','content':[{'type':'text','text':'Первый Sales'}]}])
    slide = payload['slides'][0]
    item['slideId'] = slide['id']
    slide.update(items=[item],itemCount=1,maxLayer=1)
    payload['slides'] = [slide]
    set_presentation_json(api_client, content_auth_token, pid, payload)
    iid = int(item['id'])
    _open_template(page, ui_base_url, pid)
    _item_locator(page,iid).click()
    _open_item_side_menu(page)
    _expand_additional_options(page)
    _uppercase_toggle(page).click()
    from tests.ui.test_editor_text_blocks import _focus_text_editor_for_typing
    from tests.ui.test_editor_format_painter import _select_text_range
    _focus_text_editor_for_typing(page,str(iid))
    _select_text_range(page,iid,start=len('Первый Sales'),length=0)
    page.keyboard.press('Enter')
    page.keyboard.insert_text('Новый ёж ')
    page.evaluate("text => navigator.clipboard.writeText(text)", 'paste AbЯ')
    page.keyboard.press('ControlOrMeta+V')
    page.locator('#editorLayer').click(position={'x':10,'y':10})
    page.screenshot(path='.reports/28438-newline-paste.png')
    expected = 'Первый SalesНовый ёж paste AbЯ'
    def saved(current):
        Path('.reports/28438-newline-paste.json').write_text(json.dumps(current,ensure_ascii=False))
        value = _text_item(current,iid)['value']
        return ''.join(c for c,_ in _marked_characters(value)) == expected
    wait_for_presentation_json(page,api_client,content_auth_token,pid,saved,
        description='Перенос строки и настоящая вставка сохранены',timeout_ms=20000)
    before = _text_item(get_presentation_json(api_client,content_auth_token,pid),iid)['value']
    assert len(before) >= 2 or 'hardBreak' in json.dumps(before)
    _open_template(page,ui_base_url,pid)
    chars = _rendered_character_case(page,iid)
    assert chars and all(upper for _,upper in chars)
    _item_locator(page,iid).click()
    _open_item_side_menu(page)
    _expand_additional_options(page)
    _uppercase_toggle(page).click()
    wait_for_presentation_json(page,api_client,content_auth_token,pid,
        lambda current: _text_item(current,iid).get('isUppercase') is False,
        description='OFF после вставки сохранён',timeout_ms=20000)
    assert _text_item(get_presentation_json(api_client,content_auth_token,pid),iid)['value'] == before
    chars = _rendered_character_case(page,iid)
    assert chars and not any(upper for _,upper in chars)


@pytest.mark.ui
@pytest.mark.parametrize('annotation_kind',['levelLine','diffArrow'])
def test_chart_annotation_uppercase_observation(
    content_authed_page, ui_base_url, api_client, content_auth_token, annotation_kind,
):
    from tests.ui.test_editor_thinkcell_import import (
        _import_owned_pptx, _show_imported_slide, _difference_arrow_snapshot,
    )
    page = content_authed_page
    source = Path(__file__).resolve().parents[2] / 'data/pptx/thinkcell/thinkcell-regression-core.pptx'
    owned = _import_owned_pptx(page,api_client,content_auth_token,ui_base_url,source)
    try:
        pid,payload = next(owned)
        Path(f'.reports/28438-chart-{annotation_kind}-import.json').write_text(json.dumps(payload,ensure_ascii=False))
        slide = payload['slides'][4]
        target = next(c for c in slide['items'] if c.get('type') == 'chart')
        _show_imported_slide(page,slide)
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        canvas = parent.locator('canvas').first
        expect(canvas).to_be_visible(timeout=20000)
        canvas.click(button='right')
        Path(f'.reports/28438-chart-{annotation_kind}-annotation-menu.txt').write_text(page.locator('body').aria_snapshot())
        page.screenshot(path=f'.reports/28438-chart-{annotation_kind}-annotation-menu.png')
        icons=page.locator('.radial-menu_option > .menu-option_content:not(.menu-option_content__disabled):not(.menu-option_content__invisible):visible')
        expect(icons.first).to_be_visible(timeout=10000)
        labels=[]
        chosen=None
        for index in range(icons.count()):
            icon=icons.nth(index)
            icon.hover()
            tip=page.locator('.tippy-content:visible').last
            expect(tip).to_be_visible(timeout=3000)
            label=tip.inner_text().strip()
            labels.append(label)
            if label == 'Линия уровня':
                chosen=icon
                break
        Path(f'.reports/28438-chart-{annotation_kind}-radial-labels.json').write_text(json.dumps(labels,ensure_ascii=False))
        assert chosen is not None, labels
        chosen.click()
        page.screenshot(path=f'.reports/28438-chart-{annotation_kind}-level-created.png')
        Path(f'.reports/28438-chart-{annotation_kind}-level-menu.txt').write_text(page.locator('body').aria_snapshot())
        Path(f'.reports/28438-chart-{annotation_kind}-level-dom.html').write_text(parent.inner_html())
        if annotation_kind == 'diffArrow':
            points=canvas.evaluate("""canvas=>{
                let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
                for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
                    const cc=h.memoizedState?.current?.editor?.chartController;if(!cc)continue;
                    const ch=cc.currentChart,r=canvas.getBoundingClientRect();
                    const meta=ch.data.datasets.map((_,i)=>ch.getDatasetMeta(i)).find(m=>m.type==='bar');if(!meta)throw Error('Нет столбчатого ряда');return [meta.data[0],meta.data[meta.data.length-1]].map(e=>{const p=e.getCenterPoint(true);return {x:r.x+p.x*r.width/ch.width,y:r.y+p.y*r.height/ch.height};});
                }throw Error('Нет пассивного chart reference');
            }""")
            assert len(points)==2
            page.mouse.click(points[0]['x'],points[0]['y'],button='right')
            icons=page.locator('.radial-menu_option > .menu-option_content:not(.menu-option_content__disabled):not(.menu-option_content__invisible):visible')
            expect(icons.first).to_be_visible(timeout=10000)
            chosen=None
            for index in range(icons.count()):
                icon=icons.nth(index)
                icon.hover()
                tip=page.locator('.tippy-content:visible').last
                expect(tip).to_be_visible(timeout=3000)
                if tip.inner_text().strip()=='Разница уровней':
                    chosen=icon
                    break
            assert chosen is not None,'Нет команды Разница уровней'
            chosen.click()
            page.mouse.move(points[1]['x'],points[1]['y'])
            page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
            page.mouse.click(points[1]['x'],points[1]['y'])
        def observe_annotations():
            return parent.locator('canvas').first.evaluate("""canvas=>{
            let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
            for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
                const cc=h.memoizedState?.current?.editor?.chartController;if(!cc)continue;
                const ch=cc.currentChart,r=canvas.getBoundingClientRect();
                const hit = e => {
                    const l=e.label;if(!l)return null;
                    const c=l.getCenterPoint(true),w=l.width||24,h=l.height||24;
                    for(const dy of [-0.25,0.25,0])for(const dx of [-0.25,0.25,0]){
                        const x=c.x+dx*w,y=c.y+dy*h;
                        const sx=r.x+x*r.width/ch.width,sy=r.y+y*r.height/ch.height;
                        if(l.inRange(x,y) && document.elementFromPoint(sx,sy)===canvas)return {x:sx,y:sy};
                    }return null;
                };
                return ch.$annotations.elements.map(e=>({type:e.options.type,id:e.options.id,keys:Object.keys(e),hit:hit(e),model:cc.currentChartData.getAnnotation(e.options.type,e.options.id),
                    label:e.label?{x:r.x+e.label.getCenterPoint(true).x*r.width/ch.width,y:r.y+e.label.getCenterPoint(true).y*r.height/ch.height,content:e.label.options.content,font:e.label.options?.font}:null}));
            }throw Error('Нет пассивного chart reference');
        }""")
        annotations=observe_annotations()
        Path(f'.reports/28438-chart-{annotation_kind}-level-render.json').write_text(json.dumps(annotations,ensure_ascii=False,indent=2))
        candidates=[a for a in annotations if a['type']==annotation_kind and a.get('label')]
        assert len(candidates)==1,annotations
        assert candidates[0].get('id') != 'temp_diffArrowAnnotation'
        if annotation_kind == 'diffArrow':
            # API задаёт только текст fixture; uppercase переключается ниже через UI.
            from tests.ui.test_editor_thinkcell_import import _save_and_reopen_import
            fixture=get_presentation_json(api_client,content_auth_token,pid)
            fixture_chart=next(i for i in _all_items(fixture) if i.get('id')==target['id'])
            chart_data=json.loads(fixture_chart['chartData'])
            arrows=[candidates[0]['model']]
            assert arrows[0] and arrows[0].get('id')==candidates[0]['id'], arrows
            arrows[0].setdefault('labelFormat',{})['templates']=[{'before':'','after':'Уровень Sales','hideValue':True}]
            chart_data['diffArrows']=arrows
            fixture_chart['chartData']=json.dumps(chart_data,ensure_ascii=False)
            fixture_slide=next(sl for sl in fixture['slides'] if sl['id']==slide['id'])
            fixture_slide.update({'items':[fixture_chart],'itemCount':1,'maxLayer':fixture_chart.get('layer',1)})
            fixture['slides']=[fixture_slide]
            from tests.ui.editor_regression_helpers import open_owned_editor
            page.goto(f'{ui_base_url}/dashboard/presentations',wait_until='networkidle')
            set_presentation_json(api_client,content_auth_token,pid,fixture)
            readback=get_presentation_json(api_client,content_auth_token,pid)
            check=json.loads(next(i for i in _all_items(readback) if i.get('id')==target['id'])['chartData'])
            assert check['diffArrows'][0]['labelFormat']['templates']==arrows[0]['labelFormat']['templates']
            open_owned_editor(page,ui_base_url,pid)
            _show_imported_slide(page,slide)
            parent.dblclick()
            ready=next(a for a in observe_annotations() if a['type']=='diffArrow')
            assert 'Уровень Sales' in json.dumps(ready['label']['content'],ensure_ascii=False),ready
            Path('.reports/28438-chart-diffArrow-fixture.json').write_text(json.dumps({'setup':'API_LABEL_ONLY','id':pid,'annotation':arrows[0]},ensure_ascii=False))
            page.locator('#editorLayer').click(position={'x':10,'y':10})
        else:
            point=candidates[0]['hit']
            assert point is not None, 'Подпись перекрыта: нет доступной точки canvas'
            page.mouse.click(point['x'],point['y'])
            page.screenshot(path=f'.reports/28438-chart-{annotation_kind}-label-selected.png')
            Path(f'.reports/28438-chart-{annotation_kind}-label-selected.txt').write_text(page.locator('body').aria_snapshot())
            editable=page.locator('.template-editable-element[contenteditable="true"]:visible')
            expect(editable).to_have_count(1)
            editable.click()
            page.keyboard.insert_text('Уровень Sales ')
            page.locator('#editorLayer').click(position={'x':10,'y':10})
        panel,toggle=_global_toggle(page,'Диаграмма')
        expect(toggle).to_have_attribute('aria-pressed','false')
        toggle.click()
        panel.get_by_role('button',name='Сохранить',exact=True).click()
        panel.get_by_role('button',name='Назад',exact=True).click()
        _show_imported_slide(page,slide)
        parent.dblclick()
        upper=observe_annotations()
        Path(f'.reports/28438-chart-{annotation_kind}-uppercase-render.json').write_text(json.dumps(upper,ensure_ascii=False,indent=2))
        page.screenshot(path=f'.reports/28438-chart-{annotation_kind}-uppercase.png')
        line=next(a for a in upper if a['type']==annotation_kind)
        rendered=json.dumps(line['label']['content'],ensure_ascii=False)
        assert 'УРОВЕНЬ SALES' in rendered, rendered
        panel,toggle=_global_toggle(page,'Диаграмма')
        expect(toggle).to_have_attribute('aria-pressed','true')
        toggle.click()
        panel.get_by_role('button',name='Сохранить',exact=True).click()
        panel.get_by_role('button',name='Назад',exact=True).click()
        from tests.ui.test_editor_thinkcell_import import _save_and_reopen_import
        persisted=_save_and_reopen_import(page,api_client,content_auth_token,ui_base_url,pid)
        _show_imported_slide(page,slide)
        parent.dblclick()
        normal=next(a for a in observe_annotations() if a['type']==annotation_kind)
        rendered=json.dumps(normal['label']['content'],ensure_ascii=False)
        assert 'Уровень Sales' in rendered,rendered
        saved_chart=next(i for i in _all_items(persisted) if i.get('id')==target['id'])
        before_values=[d.get('values') for d in json.loads(target['chartData']).get('datasets',[])]
        after_values=[d.get('values') for d in json.loads(saved_chart['chartData']).get('datasets',[])]
        assert before_values and after_values==before_values
        Path(f'.reports/28438-chart-{annotation_kind}-level-persisted.json').write_text(json.dumps(persisted,ensure_ascii=False))
    finally:
        owned.close()


def _global_toggle(page, label):
    from tests.ui.test_editor_custom_fonts import _select_style
    page.locator('[data-modal-type="settings"]').click()
    page.mouse.move(5,5)
    page.get_by_text('Настройки стиля',exact=True).filter(visible=True).click()
    panel = page.locator('.setting-page')
    expect(panel).to_be_visible(timeout=20000)
    _select_style(page,label)
    menu = panel.locator('.menu-section-setting-page')
    toggle = menu.get_by_role('button',name='Uppercase toggle',exact=True)
    if not toggle.is_visible():
        menu.locator('[title="Дополнительные опции"] > div:first-child button').click()
    return panel,toggle


@pytest.mark.ui
def test_global_uppercase_cancel_then_off(
    content_authed_page, ui_base_url, api_client, content_auth_token, uppercase_owned_template,
):
    from tests.ui.test_editor_text_blocks import _create_text_block
    page = content_authed_page
    pid = uppercase_owned_template
    test_global_uppercase_main_existing_and_future(page,ui_base_url,api_client,content_auth_token,pid,'Основной текст','main')
    before = get_presentation_json(api_client,content_auth_token,pid)
    ids = [int(i['id']) for i in _all_items(before) if i.get('type') == 'text']
    panel,toggle = _global_toggle(page,'Основной текст')
    expect(toggle).to_have_attribute('aria-pressed','true')
    toggle.click()
    panel.get_by_role('button',name='Отмена',exact=True).click()
    if panel.is_visible():
        panel.get_by_role('button',name='Назад',exact=True).click()
    _open_template(page,ui_base_url,pid)
    assert get_presentation_json(api_client,content_auth_token,pid)['fonts']['main']['isUppercase'] is True
    for iid in ids:
        chars = _rendered_character_case(page,iid)
        assert chars and all(flag for _,flag in chars)
    panel,toggle = _global_toggle(page,'Основной текст')
    toggle.click()
    panel.get_by_role('button',name='Сохранить',exact=True).click()
    panel.get_by_role('button',name='Назад',exact=True).click()
    wait_for_presentation_json(page,api_client,content_auth_token,pid,
        lambda p:p['fonts']['main'].get('isUppercase') is False,
        description='Глобальное OFF сохранено',timeout_ms=20000)
    _open_template(page,ui_base_url,pid)
    for iid in ids:
        chars = _rendered_character_case(page,iid)
        assert chars and not any(flag for _,flag in chars)
    new_id = int(_create_text_block(page,'Основной текст','main'))
    page.keyboard.insert_text('После OFF Sales')
    page.keyboard.press('Escape')
    chars = _rendered_character_case(page,new_id)
    assert chars and not any(flag for _,flag in chars)


@pytest.mark.ui
def test_global_uppercase_lists_and_other_role(
    content_authed_page, ui_base_url, api_client, content_auth_token, uppercase_owned_template,
):
    from tests.ui.test_editor_text_blocks import _create_text_block
    page = content_authed_page
    pid = uppercase_owned_template
    payload = get_presentation_json(api_client,content_auth_token,pid)
    slide = payload['slides'][0]
    slide.update(items=[],itemCount=0,maxLayer=0)
    payload['slides'] = [slide]
    for role in ['main','list']:
        payload.setdefault('fonts',{}).setdefault(role,{})['isUppercase'] = False
    set_presentation_json(api_client,content_auth_token,pid,payload)
    _open_template(page,ui_base_url,pid)
    ids = []
    for label,kind in [('Маркированый список','list_bullet'),('Нумерованый список','list_number'),('Основной текст','main')]:
        iid = int(_create_text_block(page,label,kind))
        page.keyboard.insert_text('Список Sales')
        page.keyboard.press('Escape')
        ids.append(iid)
    wait_for_presentation_json(page,api_client,content_auth_token,pid,
        lambda p:all(any(int(i.get('id',-1))==iid for i in _all_items(p)) for iid in ids),
        description='Исходные объекты списка сохранены',timeout_ms=20000)
    panel,toggle = _global_toggle(page,'Маркированный список')
    expect(toggle).to_have_attribute('aria-pressed','false')
    toggle.click()
    panel.get_by_role('button',name='Сохранить',exact=True).click()
    panel.get_by_role('button',name='Назад',exact=True).click()
    wait_for_presentation_json(page,api_client,content_auth_token,pid,
        lambda p:p['fonts']['list'].get('isUppercase') is True,
        description='Глобальный uppercase списка сохранён',timeout_ms=20000)
    _open_template(page,ui_base_url,pid)
    for iid in ids[:2]:
        chars = _rendered_character_case(page,iid)
        assert chars and all(flag for _,flag in chars)
    chars = _rendered_character_case(page,ids[2])
    assert chars and not any(flag for _,flag in chars)
    new_id = int(_create_text_block(page,'Маркированый список','list_bullet'))
    page.keyboard.insert_text('Новый Sales')
    page.keyboard.press('Escape')
    chars = _rendered_character_case(page,new_id)
    assert chars and all(flag for _,flag in chars)


@pytest.mark.ui
def test_global_uppercase_across_slides_and_create_after_reopen(
    content_authed_page, ui_base_url, api_client, content_auth_token, uppercase_owned_template,
):
    from copy import deepcopy
    from tests.ui.test_editor_thinkcell_import import _show_imported_slide
    from tests.ui.test_editor_text_blocks import _create_text_block
    page=content_authed_page
    pid=uppercase_owned_template
    payload=get_presentation_json(api_client,content_auth_token,pid)
    item=deepcopy(next(i for i in _all_items(payload) if i.get('type')=='text'))
    item.update(textType='main',left=240,top=260,width=500,height=120,value=[{'type':'paragraph','content':[{'type':'text','text':'Два слайда Sales'}]}])
    item.pop('isUppercase',None)
    first=payload['slides'][0]
    item['slideId']=first['id']
    first.update(items=[item],itemCount=1,maxLayer=1)
    second=deepcopy(first)
    second['id']=max(s['id'] for s in payload['slides'])+1
    second['items'][0]['id']=int(item['id'])+10000
    second['items'][0]['slideId']=second['id']
    payload['slides']=[first,second]
    payload.setdefault('fonts',{}).setdefault('main',{})['isUppercase']=False
    set_presentation_json(api_client,content_auth_token,pid,payload)
    _open_template(page,ui_base_url,pid)
    panel,toggle=_global_toggle(page,'Основной текст')
    toggle.click()
    panel.get_by_role('button',name='Сохранить',exact=True).click()
    panel.get_by_role('button',name='Назад',exact=True).click()
    wait_for_presentation_json(page,api_client,content_auth_token,pid,
        lambda p:p['fonts']['main'].get('isUppercase') is True,
        description='Глобальный ON для двух слайдов сохранён',timeout_ms=20000)
    _open_template(page,ui_base_url,pid)
    for slide in [first,second]:
        _show_imported_slide(page,slide)
        chars=_rendered_character_case(page,int(slide['items'][0]['id']))
        assert chars and all(flag for _,flag in chars)
    iid=int(_create_text_block(page,'Основной текст','main'))
    page.keyboard.insert_text('После reopen Sales')
    page.keyboard.press('Escape')
    chars=_rendered_character_case(page,iid)
    assert chars and all(flag for _,flag in chars)


@pytest.mark.ui
@pytest.mark.parametrize('text_type', ['main', 'title'])
@pytest.mark.parametrize('local_setting', ['missing', 'false'])
@pytest.mark.parametrize('selection_mode', ['frame', 'all-characters'])
def test_uppercase_cold_open_selection_modes(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template, text_type, local_setting, selection_mode,
):
    """F03/F04/F10: объект и выделение всех символов — разные пользовательские пути.

    Global OFF задаётся только в disposable предусловии. До первого действия
    настройки стиля не открываются. Отсутствующий локальный флаг сохраняется
    отсутствующим: его принудительная инициализация могла скрывать дефект.
    """
    from tests.ui.test_editor_text_blocks import _wait_for_snapshot_item_state, _selected_text_move_border
    from tests.ui.test_editor_format_painter import _select_text_all

    page = content_authed_page
    template_id = uppercase_owned_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    item = next(i for i in _all_items(payload) if i.get('type') == 'text')
    source = 'Продажи Sales ёж №1'
    item['value'] = [{'type': 'paragraph', 'content': [{'type': 'text', 'text': source}]}]
    item['textType'] = text_type
    item.pop('isUppercase', None)
    if local_setting == 'false':
        item['isUppercase'] = False
    slide = payload['slides'][0]
    item.update({'slideId': slide['id'], 'left': 240, 'top': 260, 'width': 500, 'height': 120})
    slide.update({'items': [item], 'itemCount': 1, 'maxLayer': 1})
    payload['slides'] = [slide]
    for style in payload.get('fonts', {}).values():
        if isinstance(style, dict):
            style['isUppercase'] = False
    payload.setdefault('fonts', {}).setdefault(text_type, {})['isUppercase'] = False
    set_presentation_json(api_client, content_auth_token, template_id, payload)
    readback = get_presentation_json(api_client, content_auth_token, template_id)
    item_id = int(item['id'])
    assert _text_item(readback, item_id)['value'] == item['value']
    if local_setting == 'missing':
        assert 'isUppercase' not in _text_item(readback, item_id), 'Предусловие missing нормализовано сервером'
    else:
        assert _text_item(readback, item_id)['isUppercase'] is False
    assert readback['fonts'][text_type]['isUppercase'] is False

    try:
        _open_template(page, ui_base_url, template_id)
        _item_locator(page, item_id).click(position={"x": 2, "y": 2})
        if selection_mode == "frame":
            border = _selected_text_move_border(page)
            box = border.bounding_box()
            assert box, "Рамка объекта не найдена"
            border.click(position={"x": box["width"] / 2, "y": 1})
            _wait_for_snapshot_item_state(page, str(item_id), selected=True, editing=False)
        allure.attach(page.screenshot(), "Состояние до открытия панели", allure.attachment_type.PNG)
        _open_item_side_menu(page)
        _expand_additional_options(page)
        if selection_mode == 'all-characters':
            page.locator(f'[data-yandex-hover-shield="{item_id}"]').dblclick()
            _select_text_all(page, item_id)
            assert page.evaluate('window.getSelection().toString()') == source
            _wait_for_snapshot_item_state(page, str(item_id), editing=True)
        else:
            _wait_for_snapshot_item_state(page, str(item_id), selected=True, editing=False)
            assert page.evaluate('window.getSelection().toString()') == ''
        assert _rendered_character_case(page, item_id) == [[c, False] for c in source]
        expect(_uppercase_toggle(page)).to_have_attribute('aria-pressed', 'false')
        evidence_name = f'28438-cold-{text_type}-{local_setting}-{selection_mode}'
        allure.attach(page.screenshot(), evidence_name + '-before', allure.attachment_type.PNG)
        _uppercase_toggle(page).click()
        try:
            page.wait_for_function("""id => {
                const root = document.querySelector(`#editorLayer [role="textbox"][data-text-id="${id}"]`);
                if (!root) return false;
                const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
                let node; let count = 0;
                while ((node = walker.nextNode())) {
                    if (!node.textContent.trim()) continue;
                    count++;
                    if (getComputedStyle(node.parentElement).textTransform !== 'uppercase') return false;
                }
                return count > 0;
            }""", arg=item_id, timeout=10000)
            assert _rendered_character_case(page, item_id) == [[c, True] for c in source]
            saved = wait_for_presentation_json(page, api_client, content_auth_token, template_id,
                lambda current: _text_item(current, item_id).get('isUppercase') is True
                    or all(marked for _, marked in _marked_characters(_text_item(current, item_id)['value'])),
                description='Локальное uppercase сохранено без предварительного применения стиля', timeout_ms=20000)
            assert saved['fonts'][text_type]['isUppercase'] is False
            assert ''.join(c for c, _ in _marked_characters(_text_item(saved, item_id)['value'])) == source
            _open_template(page, ui_base_url, template_id)
            assert _rendered_character_case(page, item_id) == [[c, True] for c in source]
        finally:
            Path('.reports').mkdir(exist_ok=True)
            page.screenshot(path=f'.reports/{evidence_name}.png')
            allure.attach(page.screenshot(), evidence_name + '-after', allure.attachment_type.PNG)

    finally:
        Path(".reports").mkdir(exist_ok=True)
        prefix = f".reports/28438-cold-{text_type}-{local_setting}-{selection_mode}-diagnostic"
        page.screenshot(path=prefix + ".png")
        Path(prefix + ".json").write_text(json.dumps(page.evaluate("() => ({snapshot: window.__SLIDER_QA__?.getTextAriaSnapshot?.(), selection: window.getSelection()?.toString(), active: document.activeElement?.outerHTML})"), ensure_ascii=False))


@pytest.mark.ui
@pytest.mark.parametrize('selection_mode', ['partial', 'all'])
def _run_28896_body(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template, selection_mode, diag, neighbor_text=False,
):
    """28896: выделение текста переживает панель и переключение объектов.

    Oracle карточки 28896: частичное/полное выделение -> верхний регистр ->
    клик на другой объект -> повторный клик в текст: ожидается курсор без
    восстановления старого выделения; при обращении к кнопкам форматирования
    выделение сохраняется до выхода из редактирования; после выхода ввод
    не задваивается и не переносит старое выделение.
    Источник правки: ветка t_28896 @
    328abfe9d6a59a9c8cf4bfd82c077da2692ac681 (RightRoundButton
    onMouseDown preventDefault, preserveSelectionOnToolBlurRef,
    collapseTextSelection).
    """
    from tests.ui.test_editor_format_painter import _select_text_all
    from tests.ui.test_editor_text_blocks import _wait_for_snapshot_item_state
    from tests.ui.helpers.presentation_fixtures import _shape_item

    import time

    page = content_authed_page
    template_id = uppercase_owned_template
    evidence_dir = Path(diag.get('evidence_dir',
        '/Volumes/SliderCS/slider/slider-web-control-plane/'
        '.reports/release-bugs-2026-10-12/28896'))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    source = 'Продажи решений 2024'

    payload = get_presentation_json(api_client, content_auth_token, template_id)
    item = next(i for i in _all_items(payload) if i.get('type') == 'text')
    item_id = int(item['id'])
    item['value'] = [{'type': 'paragraph', 'content': [{'type': 'text', 'text': source}]}]
    item['textType'] = 'main'
    item.pop('isUppercase', None)
    item.update({'slideId': payload['slides'][0]['id'], 'left': 240, 'top': 260,
                 'width': 500, 'height': 120})
    slide = payload['slides'][0]
    shape = _shape_item(id=item_id + 7000, shapeType='square', top=620, left=520,
                        width=160, height=90, zIndex=2)
    shape['slideId'] = slide['id']
    if neighbor_text:
        import copy
        shape = copy.deepcopy(item)
        shape.update(id=item_id + 7000, top=620, zIndex=2)
        shape['value'] = [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Итоги квартала'}]}]
    shape_id = int(shape['id'])
    slide['items'] = [item, shape]
    slide['itemCount'] = 2
    slide['maxLayer'] = 2
    for style in payload.get('fonts', {}).values():
        if isinstance(style, dict):
            style.pop('isUppercase', None)
    set_presentation_json(api_client, content_auth_token, template_id, payload)

    def _iter_texts(value):
        if isinstance(value, dict):
            if value.get('type') == 'text' and isinstance(value.get('text'), str):
                yield value['text']
            for sub in value.values():
                yield from _iter_texts(sub)
        elif isinstance(value, list):
            for sub in value:
                yield from _iter_texts(sub)

    _open_template(page, ui_base_url, template_id)
    _item_locator(page, item_id).click()
    page.wait_for_timeout(400)
    diag['checks']['shield_count'] = page.evaluate(
        "document.querySelectorAll('[data-yandex-hover-shield]').length"
    )
    page.locator(f'#editorLayer [data-text-id="{item_id}"]').first.dblclick()
    _wait_for_snapshot_item_state(page, str(item_id), editing=True)

    if selection_mode == 'all':
        _select_text_all(page, item_id)
        expected = source
    else:
        # штатное выделение слова двойным кликом; точка dblclick = центр
        # редактируемого текста, что детерминированно даёт слово «решений»
        expected = 'решений'
    if selection_mode == 'partial':
        expected_case = ([[c, False] for c in 'Продажи ']
                         + [[c, True] for c in 'решений']
                         + [[c, False] for c in ' 2024'])
    else:
        expected_case = [[c, True] for c in source]
    selected = page.evaluate('window.getSelection()?.toString() || ""')
    assert selected == expected, f'28896: выделение не создано: {selected!r} != {expected!r}'
    diag['checks']['selection_initial'] = selected
    page.screenshot(path=str(evidence_dir / f'28896-{selection_mode}-1-initial-selection.png'))

    # (1) открытие панели ('…' RightRoundButton) сохраняет выделение — ядро фикса
    _open_item_side_menu(page)
    page.wait_for_timeout(300)
    sel_after_menu = page.evaluate('window.getSelection()?.toString() || ""')
    diag['checks']['selection_after_menu_open'] = sel_after_menu
    page.screenshot(path=str(evidence_dir / f'28896-{selection_mode}-2-menu-open.png'))
    assert sel_after_menu == expected, f'28896: открытие панели сбросило выделение: {sel_after_menu!r}'

    # (2) применение регистра сохраняет выделение (reviewer fix #1)
    _expand_additional_options(page)
    _uppercase_toggle(page).click()
    if selection_mode == 'all':
        page.wait_for_function(
            'text => getComputedStyle(text).textTransform === "uppercase"',
            arg=page.locator(f'#editorLayer [role="textbox"][data-text-id="{item_id}"]').element_handle(),
            timeout=10000,
        )
    else:
        deadline = time.time() + 10
        case_ok = False
        while time.time() < deadline:
            try:
                case_ok = _rendered_character_case(page, item_id) == expected_case
            except Exception:
                case_ok = False
            if case_ok:
                break
            page.wait_for_timeout(250)
        assert case_ok, '28896: частичный регистр не применился к выделенному слову'
    sel_after_toggle = page.evaluate('window.getSelection()?.toString() || ""')
    diag['checks']['selection_after_toggle'] = sel_after_toggle
    page.screenshot(path=str(evidence_dir / f'28896-{selection_mode}-3-after-toggle.png'))
    # выделение сохраняется как ДИАПАЗОН; сам текст после применения
    # регистра отображается в верхнем регистре — сравниваем без учёта регистра
    assert sel_after_toggle.upper() == expected.upper(), \
        f'28896: применение регистра сбросило выделение: {sel_after_toggle!r}'

    try:
        wait_for_presentation_json(
            page, api_client, content_auth_token, template_id,
            lambda current: _text_item(current, item_id).get('isUppercase') is True
            or 'uppercase' in json.dumps(_text_item(current, item_id), ensure_ascii=False).lower(),
            description='28896: регистр сохранён в презентации',
            timeout_ms=20000,
        )
    except Exception as exc:
        diag['checks']['persisted_error'] = type(exc).__name__
        diag['checks']['persisted_item'] = _text_item(
            get_presentation_json(api_client, content_auth_token, template_id), item_id)
        (evidence_dir / f'selection-runtime-{selection_mode}.json').write_text(
            json.dumps(diag, ensure_ascii=False, indent=2), encoding='utf-8')
        raise

    # (3) сценарий багрепорта: клик по другому объекту -> повторный клик в текст
    toolbar_box = page.evaluate("""() => {
        const el = document.querySelector('#editorLayer [role="toolbar"][id="editContent"]')
            || document.querySelector('#editContent[role="toolbar"]');
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return {x: r.x, y: r.y, w: r.width, h: r.height};
    }""")
    shape_box = page.locator(f'#editorLayer #item_parent[data-id="{shape_id}"]').bounding_box()
    diag['checks']['toolbar_box_before_object_click'] = toolbar_box
    diag['checks']['shape_box_before_object_click'] = shape_box
    if toolbar_box and shape_box:
        overlap = not (shape_box['x'] >= toolbar_box['x'] + toolbar_box['w']
                       or shape_box['x'] + shape_box['width'] <= toolbar_box['x']
                       or shape_box['y'] >= toolbar_box['y'] + toolbar_box['h']
                       or shape_box['y'] + shape_box['height'] <= toolbar_box['y'])
        diag['checks']['shape_toolbar_overlap'] = overlap
        assert not overlap, f'28896: фигура перекрыта тулбаром: {toolbar_box} / {shape_box}'
    page.screenshot(path=str(evidence_dir / f'28896-{selection_mode}-4-before-object-click.png'))
    try:
        page.locator(f'#editorLayer #item_parent[data-id="{shape_id}"]').click()
    except Exception as exc:
        diag['checks']['object_click_error'] = type(exc).__name__
        page.screenshot(path=str(evidence_dir / f'28896-{selection_mode}-object-click-fail.png'))
        raise
    page.wait_for_timeout(500)
    page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]').click()
    page.wait_for_timeout(400)
    block_selection = page.evaluate('window.getSelection()?.toString() || ""')
    diag['checks']['selection_on_single_click_return'] = block_selection
    editing_js = (
        "(() => { const s = window.__SLIDER_QA__?.getTextAriaSnapshot?.();"
        " const items = Array.isArray(s) ? s : [];"
        " return items.some(i => String(i.id) === '" + str(item_id) + "' && Boolean(i.editing)); })()"
    )
    diag['checks']['editing_on_single_click_return'] = page.evaluate(editing_js)
    page.screenshot(path=str(evidence_dir / f'28896-{selection_mode}-5-return-single-click.png'))
    assert block_selection == '', f'28896: старое выделение восстановилось при возврате: {block_selection!r}'

    # (4) вход в редактирование: двойной клик у ПЕРВОГО слова — естественное
    # выделение «Продажи»; если бы старое выделение восстановилось, здесь было бы
    # «решений» (partial) или весь текст (all). Факт фиксируем ДО перемещения каретки.
    page.locator(f'#editorLayer [data-text-id="{item_id}"]').first.dblclick(position={'x': 20, 'y': 12})
    _wait_for_snapshot_item_state(page, str(item_id), editing=True)
    page.wait_for_timeout(300)
    sel_on_edit_entry = page.evaluate('window.getSelection()?.toString() || ""')
    diag['checks']['selection_on_edit_entry'] = sel_on_edit_entry
    # сравнение без учёта регистра: при полном uppercase-режиме первое слово
    # отображается «ПРОДАЖИ»; старое выделение было бы «решений» (partial) или
    # всем текстом (all) — оба не проходят эту проверку
    assert sel_on_edit_entry.upper() == 'ПРОДАЖИ', (
        f'28896: после возврата в текст выделено {sel_on_edit_entry!r}; ожидалось '
        'естественное слово нового двойного клика (Продажи/ПРОДАЖИ) — старое '
        'выделение не должно восстанавливаться (карточка 28896: ожидается курсор, '
        'без восстановления старого выделения)'
    )
    import platform as _platform

    expected_text = source + ' +'
    if neighbor_text:
        editable = page.locator(f'#editorLayer [data-text-id="{item_id}"]').first
        editable.click(position={'x': 120, 'y': 12})
        caret = page.evaluate("""() => {
            const s = window.getSelection();
            if (!s || !s.rangeCount) return {collapsed: false};
            const r = s.getRangeAt(0);
            const root = r.startContainer.parentElement?.closest('[contenteditable="true"]');
            if (!root) return {collapsed: r.collapsed, offset: null};
            const prefix = r.cloneRange(); prefix.selectNodeContents(root);
            prefix.setEnd(r.startContainer, r.startOffset);
            return {collapsed: r.collapsed, offset: prefix.toString().length, selected: s.toString()};
        }""")
        diag['checks']['plain_click_caret_before_typing'] = caret
        assert caret.get('collapsed') is True and caret.get('selected') == ''
        offset = caret.get('offset')
        assert isinstance(offset, int) and 0 <= offset <= len(source), caret
        expected_text = source[:offset] + ' +' + source[offset:]
    else:
        if _platform.system() == 'Darwin':
            page.keyboard.press('Meta+ArrowDown')  # каретка в конец всего текста — только для сценария вставки
        else:
            page.keyboard.press('Control+End')
    page.wait_for_timeout(300)
    sel_collapsed = page.evaluate('window.getSelection()?.toString() || ""')
    diag['checks']['selection_after_caret_end'] = sel_collapsed
    assert sel_collapsed == '', f'28896: выделение не схлопнулось в каретку: {sel_collapsed!r}'

    # (5) ввод не задваивается; сохранение ждём через wait_for_presentation_json
    page.keyboard.insert_text(' +')
    page.keyboard.press('Escape')
    try:
        wait_for_presentation_json(
            page, api_client, content_auth_token, template_id,
            lambda current: ''.join(_iter_texts(_text_item(current, item_id)['value'])) == expected_text,
            description='28896: ввод сохранён ровно один раз',
            timeout_ms=20000,
        )
    except Exception as exc:
        saved_now = _text_item(
            get_presentation_json(api_client, content_auth_token, template_id), item_id)
        diag['checks']['typing_error'] = type(exc).__name__
        diag['checks']['saved_value_after_typing'] = saved_now.get('value')
        (evidence_dir / f'selection-runtime-{selection_mode}.json').write_text(
            json.dumps(diag, ensure_ascii=False, indent=2), encoding='utf-8')
        raise
    diag['checks']['text_after_typing'] = expected_text

    # (6) reopen: текст и регистр сохраняются
    _open_template(page, ui_base_url, template_id)
    final_payload = get_presentation_json(api_client, content_auth_token, template_id)
    final_text = ''.join(_iter_texts(_text_item(final_payload, item_id)['value']))
    diag['checks']['final_text_after_reopen'] = final_text
    assert final_text == expected_text, f'28896: текст после reopen: {final_text!r}'
    if selection_mode == 'all':
        assert _text_item(final_payload, item_id).get('isUppercase') is True
        if neighbor_text:
            reopened = page.locator(f'#editorLayer [role="textbox"][data-text-id="{item_id}"]')
            expect(reopened).to_be_visible()
            expect(reopened).to_have_text(expected_text)
            assert reopened.evaluate("el => getComputedStyle(el).textTransform") == "uppercase"
            assert ''.join(_iter_texts(_text_item(final_payload, shape_id)['value'])) == 'Итоги квартала'
            diag['checks']['neighbor_text_unchanged'] = True
    else:
        expected_case_final = expected_case + [[c, False] for c in ' +']
        reopened_case = _rendered_character_case(page, item_id)
        diag['checks']['reopened_case_partial'] = reopened_case == expected_case_final
        assert reopened_case == expected_case_final, '28896: регистр выделенного слова потерян после reopen'
    diag['outcome'] = 'PASS'

    (evidence_dir / f'selection-runtime-{selection_mode}.json').write_text(
        json.dumps(diag, ensure_ascii=False, indent=2), encoding='utf-8'
    )


@pytest.mark.ui
@pytest.mark.parametrize('selection_mode', ['partial', 'all'])
def test_selection_survives_side_menu_and_object_switch(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template, selection_mode,
):
    evidence_dir = Path(
        '/Volumes/SliderCS/slider/slider-web-control-plane/'
        '.reports/release-bugs-2026-10-12/28896'
    )
    evidence_dir.mkdir(parents=True, exist_ok=True)
    diag = {'diagnostics_only': True, 'selection_mode': selection_mode, 'checks': {}}
    try:
        _run_28896_body(
            content_authed_page, ui_base_url, api_client, content_auth_token,
            uppercase_owned_template, selection_mode, diag,
        )
        diag['outcome'] = 'PASS'
    except Exception as exc:
        diag['outcome'] = 'ERROR'
        diag['error'] = f'{type(exc).__name__}: {exc}'[:300]
        try:
            content_authed_page.screenshot(path=str(
                evidence_dir / f'28896-{selection_mode}-failure.png'))
        except Exception:
            pass
        raise
    finally:
        (evidence_dir / f'selection-runtime-{selection_mode}.json').write_text(
            json.dumps(diag, ensure_ascii=False, indent=2), encoding='utf-8'
        )


@pytest.mark.ui
def test_neighbor_text_switch_no_stale_range_and_caret(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template,
):
    """28896: переключение на соседний ТЕКСТОВЫЙ блок и возврат (partial).

    Затронутая фиксом логика — TextParent blur/collapse при переключении
    между текстовыми объектами; режим выделения на неё не влияет (обоснование
    partial-only), регистровые marks меняют только отрисовку. Фиксируются
    РАЗДЕЛЬНО: (a) отсутствие старого диапазона при возврате (блок и editing);
    (b) обычный клик внутри редактируемого текста сразу после входа в editing
    даёт схлопнутый диапазон (caret) БЕЗ Arrow/End — реальный caret
    фиксируется offset'ом. Источник правки: t_28896 @
    328abfe9d6a59a9c8cf4bfd82c077da2692ac681.
    """
    import time as _time

    from tests.ui.test_editor_text_blocks import _wait_for_snapshot_item_state

    page = content_authed_page
    template_id = uppercase_owned_template
    evidence_dir = Path(
        '/Volumes/SliderCS/slider/slider-web-control-plane/'
        '.reports/release-bugs-2026-10-12/28896'
    )
    evidence_dir.mkdir(parents=True, exist_ok=True)
    diag = {'diagnostics_only': True, 'scenario': 'neighbor-text', 'checks': {}}

    def _dump():
        (evidence_dir / 'selection-runtime-neighbor.json').write_text(
            json.dumps(diag, ensure_ascii=False, indent=2), encoding='utf-8')

    try:
        source1 = 'Продажи решений 2024'
        source2 = 'Итоги квартала'
        payload = get_presentation_json(api_client, content_auth_token, template_id)
        texts = [i for i in _all_items(payload) if i.get('type') == 'text']
        item1, item2 = texts[0], texts[1]
        id1, id2 = int(item1['id']), int(item2['id'])
        for it, src, top in ((item1, source1, 200), (item2, source2, 620)):
            it['value'] = [{'type': 'paragraph',
                            'content': [{'type': 'text', 'text': src}]}]
            it['textType'] = 'main'
            it.pop('isUppercase', None)
            it.update({'slideId': payload['slides'][0]['id'], 'left': 240,
                       'top': top, 'width': 500, 'height': 120})
        slide = payload['slides'][0]
        slide['items'] = [item1, item2]
        slide['itemCount'] = 2
        slide['maxLayer'] = 2
        set_presentation_json(api_client, content_auth_token, template_id, payload)

        _open_template(page, ui_base_url, template_id)
        _item_locator(page, id1).click(position={'x': 2, 'y': 2})
        page.locator(f'#editorLayer [data-text-id="{id1}"]').first.dblclick()
        _wait_for_snapshot_item_state(page, str(id1), editing=True)
        sel_initial = page.evaluate('window.getSelection()?.toString() || ""')
        diag['checks']['word_selected'] = sel_initial
        assert sel_initial == 'решений'

        _open_item_side_menu(page)
        page.wait_for_timeout(300)
        assert page.evaluate(
            'window.getSelection()?.toString() || ""') == 'решений'
        _expand_additional_options(page)
        _uppercase_toggle(page).click()
        expected_case = ([[c, False] for c in 'Продажи ']
                         + [[c, True] for c in 'решений']
                         + [[c, False] for c in ' 2024'])
        deadline = _time.time() + 10
        ok = False
        while _time.time() < deadline:
            try:
                ok = _rendered_character_case(page, id1) == expected_case
            except Exception:
                ok = False
            if ok:
                break
            page.wait_for_timeout(250)
        assert ok, '28896: частичный регистр не применился'
        diag['checks']['case_applied'] = True

        # переключение на соседний ТЕКСТОВЫЙ блок
        page.locator(f'#editorLayer #item_parent[data-id="{id2}"]').click()
        page.wait_for_timeout(500)
        # возврат: одиночный клик (блок) -> отсутствие старого диапазона
        page.locator(f'#editorLayer #item_parent[data-id="{id1}"]').click()
        page.wait_for_timeout(400)
        stale = page.evaluate('window.getSelection()?.toString() || ""')
        diag['checks']['stale_range_on_block_click'] = stale
        assert stale == '', f'28896: старый диапазон восстановился при возврате: {stale!r}'

        page.locator(f'#editorLayer [data-text-id="{id1}"]').first.dblclick()
        _wait_for_snapshot_item_state(page, str(id1), editing=True)
        natural = page.evaluate('window.getSelection()?.toString() || ""')
        diag['checks']['natural_word_on_edit_entry'] = natural
        assert natural != 'решений', '28896: старый диапазон восстановился в editing'

        # (b) обычный клик внутри editing -> caret (collapsed) без Arrow/End
        editable = page.locator(f'#editorLayer [data-text-id="{id1}"]').first
        editable.click(position={'x': 120, 'y': 12})
        page.wait_for_timeout(300)
        caret_info = page.evaluate("""() => {
            const s = window.getSelection();
            if (!s || s.rangeCount === 0) return {collapsed: null, offset: null, text: ''};
            const r = s.getRangeAt(0);
            return {collapsed: r.collapsed, offset: r.startOffset, text: s.toString()};
        }""")
        diag['checks']['plain_click_caret'] = caret_info
        assert caret_info.get('collapsed') is True and caret_info.get('text') == '', (
            f'28896: обычный клик в editing не схлопнул диапазон: {caret_info!r}')

        page.keyboard.press('Escape')
        wait_for_presentation_json(
            page, api_client, content_auth_token, template_id,
            lambda current: 'решений' in json.dumps(
                _text_item(current, id1), ensure_ascii=False),
            description='28896: разметка регистра сохранена после соседнего блока',
            timeout_ms=20000)
        diag['outcome'] = 'PASS'
    except Exception as exc:
        diag['outcome'] = 'ERROR'
        diag['error'] = f'{type(exc).__name__}: {exc}'[:300]
        try:
            page.screenshot(path=str(evidence_dir / '28896-neighbor-failure.png'))
        except Exception:
            pass
        raise
    finally:
        _dump()


@pytest.mark.ui
@allure.story("полное выделение, соседний текст, каретка, ввод и повторное открытие")
def test_full_selection_neighbor_text_caret_input_persists_after_reopen(
    content_authed_page, ui_base_url, api_client, content_auth_token,
    uppercase_owned_template,
):
    """Старое полное выделение не заменяет текст при вводе после возврата."""
    evidence_dir = Path(os.getenv('SLIDER_QA_EVIDENCE_DIR', 'test-results/selection-neighbor-all'))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    diag = {'scenario': 'all-neighbor-text', 'checks': {}, 'evidence_dir': str(evidence_dir)}
    try:
        _run_28896_body(
            content_authed_page, ui_base_url, api_client, content_auth_token,
            uppercase_owned_template, 'all', diag, neighbor_text=True,
        )
    except Exception as error:
        diag.update(outcome='ERROR', error=f'{type(error).__name__}: {str(error)[:300]}')
        raise
    finally:
        (evidence_dir / 'neighbor-all-runtime.json').write_text(
            json.dumps(diag, ensure_ascii=False, indent=2), encoding='utf-8')
