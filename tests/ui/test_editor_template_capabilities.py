"""Vertical product checks for template-only Editor capabilities."""

from __future__ import annotations

import json
from datetime import datetime, timezone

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
from utils.test_layer_contracts import ExpectedStageDefect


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


def _smart_object(payload: dict) -> dict | None:
    return next(
        (
            item
            for item in _all_items(payload)
            if isinstance(item.get("smartRepeat"), dict)
            and item["smartRepeat"].get("version") == 1
        ),
        None,
    )


def _recursive_items(node) -> list[dict]:
    found: list[dict] = []
    if isinstance(node, dict):
        if "id" in node and "type" in node:
            found.append(node)
        for value in node.values():
            found.extend(_recursive_items(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_recursive_items(value))
    return found


def _walk_text(value):
    if isinstance(value, dict):
        if value.get("type") == "text" and isinstance(value.get("text"), str):
            yield value["text"]
        for nested in value.values():
            yield from _walk_text(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _walk_text(nested)


def _recursive_members(payload: dict, group_id: int) -> set[int]:
    members: set[int] = set()
    for item in _recursive_items(payload):
        if item.get("groupId") is not None:
            try:
                if int(item["groupId"]) == int(group_id):
                    members.add(int(item["id"]))
            except (TypeError, ValueError):
                pass
        shape_container = item.get("shape_container")
        if shape_container and int(item.get("id", -1)) == int(group_id):
            for child in shape_container:
                child_id = child.get("id") if isinstance(child, dict) else child
                try:
                    members.add(int(child_id))
                except (TypeError, ValueError):
                    pass
    return members


def _group_texts(payload: dict, group_id: int) -> list[str]:
    members = _recursive_members(payload, group_id)
    items = {int(item["id"]): item for item in _recursive_items(payload)}
    return sorted(
        "".join(_walk_text(items[item_id].get("value")))
        for item_id in members
        if item_id in items and items[item_id].get("type") == "text"
    )


def _group_subtree_texts(group: dict) -> list[str]:
    return sorted(
        "".join(_walk_text(item.get("value")))
        for item in _recursive_items(group.get("shape_container", []))
        if item.get("type") == "text"
    )


def _ai_by_id(payload: dict) -> dict[int, str]:
    return {
        int(item["id"]): item["aiInstruction"]
        for item in _recursive_items(payload)
        if item.get("aiInstruction")
    }


def _selected_item_ids(page: Page) -> list[int]:
    selected = page.evaluate(
        "(() => { const s = window.__SLIDER_QA__?.getFormatPainterSnapshot?.();"
        " return Array.isArray(s?.selectedItemIds) ? s.selectedItemIds : []; })()"
    )
    try:
        return [int(value) for value in selected]
    except (TypeError, ValueError):
        return []


def _select_pair(page: Page, first, first_id: int, second, second_id: int) -> list[int]:
    selected: list[int] = []
    for _ in range(3):
        first.click()
        second.click(modifiers=["Shift"])
        selected = _selected_item_ids(page)
        if {int(first_id), int(second_id)}.issubset(selected):
            return selected
    return selected


def _open_template(page: Page, ui_base_url: str, template_id: int):
    return open_editor(
        page,
        f"{ui_base_url}/dashboard/edit_web_template?presentation_id={template_id}",
    )


@allure.feature("Editor templates")
@allure.story("Legacy image fit mode follows the template save epoch")
@pytest.mark.parametrize(
    ("saved_day", "expected_mode"),
    [
        pytest.param(15, "Обычная вставка", id="before-label-fix"),
        pytest.param(17, "Вмещение", id="after-label-fix"),
    ],
)
def test_template_image_fit_mode_migrates_by_save_epoch(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
    saved_day: int,
    expected_mode: str,
):
    template_id = content_disposable_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    image = next(item for item in _all_items(payload) if item.get("type") == "image")
    image_id = int(image["id"])
    image.pop("fitType", None)
    image["isOriginalReplace"] = True
    payload["lastSaved"] = int(datetime(2026, 7, saved_day, tzinfo=timezone.utc).timestamp() * 1000)
    raw_template_list = payload.get("templateList")
    template_list = json.loads(raw_template_list) if isinstance(raw_template_list, str) else raw_template_list
    assert isinstance(template_list, list), "В тестовом шаблоне нет галереи templateList"
    gallery_images = 0
    for slide in template_list:
        for item in slide.get("items", []):
            if item.get("type") == "image":
                item.pop("fitType", None)
                item["isOriginalReplace"] = True
                gallery_images += 1
    assert gallery_images, "В галерее тестового шаблона нет изображений"
    payload["templateList"] = json.dumps(template_list, ensure_ascii=False) if isinstance(raw_template_list, str) else template_list
    set_presentation_json(api_client, content_auth_token, template_id, payload)
    seeded = get_presentation_json(api_client, content_auth_token, template_id)
    assert seeded.get("lastSaved") == payload["lastSaved"], "Не удалось сохранить эпоху тестового шаблона"
    assert (_item(seeded, image_id) or {}).get("isOriginalReplace") is True

    failures, console = _open_template(content_authed_page, ui_base_url, template_id)
    canvas_image = content_authed_page.locator(
        f'#editorLayer #item_parent[data-id="{image_id}"][data-type="image"]'
    )
    expect(canvas_image).to_be_visible(timeout=15_000)
    canvas_image.click()
    settings = resolve_actionable(
        content_authed_page.locator('[role="toolbar"] [class*="right_button"]'),
        description="кнопка настроек выбранного изображения",
    )
    settings.click()
    fit_group = content_authed_page.get_by_role("group", name="Режим вставки изображения")
    expected_button = fit_group.get_by_role("button", name=expected_mode)
    expect(expected_button).to_have_attribute("aria-pressed", "true")
    content_authed_page.reload()
    expect(canvas_image).to_be_visible(timeout=15_000)
    canvas_image.click()
    settings.click()
    expect(expected_button).to_have_attribute("aria-pressed", "true")
    assert_editor_health(content_authed_page, failures, console)


@allure.feature("Editor image settings")
@allure.story("Image settings preserve the accepted panel typography")
def test_template_image_settings_typography(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
):
    template_id = content_disposable_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    image = next(item for item in _all_items(payload) if item.get("type") == "image")
    image_id = int(image["id"])

    failures, console = _open_template(content_authed_page, ui_base_url, template_id)
    canvas_image = content_authed_page.locator(
        f'#editorLayer #item_parent[data-id="{image_id}"][data-type="image"]'
    )
    expect(canvas_image).to_be_visible(timeout=15_000)
    canvas_image.click()
    resolve_actionable(
        content_authed_page.locator('[role="toolbar"] [class*="right_button"]'),
        description="кнопка настроек выбранного изображения",
    ).click()
    expect(content_authed_page.get_by_role("group", name="Режим вставки изображения")).to_be_visible()
    content_authed_page.wait_for_function(
        "[...document.fonts].some(face => face.family.includes('Manrope') && face.status === 'loaded')",
        timeout=15_000,
    )

    for text, size, weight in (
        ("Изображение", "16px", "700"),
        ("Вставка изображения", "12px", "600"),
        ("Прозрачность", "12px", "600"),
        ("Тень", "12px", "600"),
        ("Радиус углов", "12px", "600"),
    ):
        label = content_authed_page.get_by_text(text, exact=True)
        expect(label).to_be_visible()
        expect(label).to_have_css("font-family", "Manrope")
        expect(label).to_have_css("font-size", size)
        expect(label).to_have_css("font-weight", weight)
    expect(content_authed_page.get_by_text("Заменить фото", exact=True)).to_be_visible()
    assert_editor_health(content_authed_page, failures, console)


@allure.feature("Editor templates")
@allure.story("Image placeholder fit mode persists in a disposable template")
@pytest.mark.xfail(
    strict=True,
    raises=ExpectedStageDefect,
    reason="Image placeholder fit mode меняется в UI, но не сохраняется в template JSON",
)
def test_template_image_placeholder_fit_mode_persists(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
):
    template_id = content_disposable_template
    initial = get_presentation_json(api_client, content_auth_token, template_id)
    placeholder = next(
        (
            item
            for item in _all_items(initial)
            if item.get("type") == "image" and item.get("isImagePlaceholder") is True
        ),
        None,
    )
    assert placeholder, "Disposable-шаблон не содержит image placeholder"
    placeholder_id = int(placeholder["id"])

    failures, console = _open_template(content_authed_page, ui_base_url, template_id)
    image = content_authed_page.locator(
        f'#editorLayer #item_parent[data-id="{placeholder_id}"][data-type="image"]'
    )
    expect(image).to_be_visible(timeout=15_000)
    image.click()

    settings = resolve_actionable(
        content_authed_page.locator('[role="toolbar"] [class*="right_button"]'),
        description="кнопка настроек выбранного image placeholder",
    )
    settings.click()

    fit_group = content_authed_page.get_by_role(
        "group",
        name="Режим вставки изображения",
    )
    expect(fit_group).to_be_visible(timeout=10_000)
    plain = fit_group.get_by_role("button", name="Обычная вставка")
    crop = fit_group.get_by_role("button", name="Вмещение")

    plain.click()
    expect(plain).to_have_attribute("aria-pressed", "true")
    try:
        persisted_plain = wait_for_presentation_json(
            content_authed_page,
            api_client,
            content_auth_token,
            template_id,
            lambda payload: (_item(payload, placeholder_id) or {}).get("fitType") == "cover",
            description="image placeholder persisted ordinary fit mode",
        )
    except AssertionError as error:
        actual = _item(get_presentation_json(api_client, content_auth_token, template_id), placeholder_id) or {}
        raise ExpectedStageDefect(
            "image placeholder не сохранил Обычную вставку: "
            f"fitType={actual.get('fitType')!r}, "
            f"isOriginalReplace={actual.get('isOriginalReplace')!r}"
        ) from error
    assert (_item(persisted_plain, placeholder_id) or {}).get(
        "isImagePlaceholder"
    ) is True

    crop.click()
    wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda payload: (_item(payload, placeholder_id) or {}).get("fitType") == "contain",
        description="image placeholder persisted crop fit mode",
    )
    content_authed_page.reload()
    expect(image).to_be_visible(timeout=15_000)
    image.click()
    settings.click()
    expect(crop).to_have_attribute("aria-pressed", "true")
    assert_editor_health(content_authed_page, failures, console)


@allure.feature("Editor templates")
@allure.story("Selected template items become a persisted Smart Object")
def test_template_items_create_persisted_smart_object(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
):
    template_id = content_disposable_template
    payload = get_presentation_json(api_client, content_auth_token, template_id)
    text_items = [item for item in _all_items(payload) if item.get("type") == "text"][:2]
    assert len(text_items) == 2, "Disposable-шаблон не содержит два text-объекта"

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

    create_smart_object = resolve_actionable(
        content_authed_page.get_by_role("button", name="Создать Смарт-объект"),
        description="Создать Смарт-объект",
    )
    create_smart_object.click()

    persisted = wait_for_presentation_json(
        content_authed_page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: _smart_object(current) is not None,
        description="Smart Object persisted after creation",
        timeout_ms=20_000,
    )
    smart_object = _smart_object(persisted)
    assert smart_object is not None
    assert smart_object["smartRepeat"]["source"] in {"grouped", "linked"}

    content_authed_page.reload(wait_until="commit")
    expect(content_authed_page.locator("[class*='editor']").first).to_be_visible(
        timeout=20_000
    )
    after_reload = get_presentation_json(
        api_client,
        content_auth_token,
        template_id,
    )
    assert _smart_object(after_reload) is not None
@pytest.mark.ui
def test_smart_object_separation_preserves_groups_and_content(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
):
    """28766: разъединение смарт-объекта удаляет только оболочку.

    Карточка 28766: сгруппировать текстовые блоки, добавить комментарий
    группе (aiInstruction объекта), создать смарт-объект, разъединить —
    удаляется только смарт-оболочка; исходная группа (вложенная в смарт-
    объект), комментарии и содержимое сохраняются; полная разгруппировка не
    является корректным результатом. Здесь проверяются save/readback/reopen,
    undo/redo после разъединения и повторная конверсия сохранённой группы.
    Источник правки: ветка 28766 @
    662cfc7707effd4abbed95577a5be96765c14c29 (ItemStore.unsetMsoGroup
    вместо глубокого растворения групп).
    """
    import copy as _copy
    import json as _json
    import pathlib as _pathlib
    import os

    template_id = content_disposable_template
    evidence_dir = _pathlib.Path(os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/smart-separation"))
    evidence_dir.mkdir(parents=True, exist_ok=True)
    diag: dict = {"diagnostics_only": True, "checks": {}, "gaps": []}
    failures: list = []
    console: list = []
    page = content_authed_page

    try:
        payload = get_presentation_json(api_client, content_auth_token, template_id)
        slide = payload["slides"][0]
        seeds = [i for i in _all_items(payload) if i.get("type") == "text"]
        seed = _copy.deepcopy(seeds[0]) if seeds else None
        if seed is None:
            from tests.ui.helpers.presentation_fixtures import _text_item as _factory_text
            seed = _factory_text()

        def _mk(item_id, left, top, width, height, text):
            it = _copy.deepcopy(seed)
            it.update({
                "id": item_id, "type": "text", "slideId": slide["id"],
                "left": left, "top": top, "width": width, "height": height,
                "groupId": None, "parentId": None,
                "value": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}],
            })
            it.pop("smartRepeat", None)
            return it

        text_3101 = _mk(3101, 540, 440, 200, 40, "Вложенный текст")
        text_3002 = _mk(3002, 540, 510, 240, 60, "Внешний текст")
        text_9002 = _mk(9002, 960, 470, 240, 60, "Опорный текст")
        slide["items"] = [text_3101, text_3002, text_9002]
        slide["itemCount"] = 3
        slide["maxLayer"] = 3
        payload["slides"] = [slide]
        payload["isTemplate"] = True
        set_presentation_json(api_client, content_auth_token, template_id, payload)

        failures, console = _open_template(page, ui_base_url, template_id)
        loc_3101 = page.locator('#editorLayer #item_parent[data-id="3101"][data-type="text"]')
        loc_3002 = page.locator('#editorLayer #item_parent[data-id="3002"][data-type="text"]')
        loc_9002 = page.locator('#editorLayer #item_parent[data-id="9002"][data-type="text"]')
        expect(loc_3101).to_be_visible(timeout=15_000)
        loc_3101.click()
        loc_3002.click(modifiers=["Shift"])
        group_button = resolve_actionable(
            page.locator(
                '#editContent[class*="option"]:has(> svg > path[d^="M10.5 5C11.3284 5 12 5.67157 12 6.5"])'
            ).first,
            description="кнопка группировки (исходная группа)",
        )
        group_button.click()
        persisted_g1 = wait_for_presentation_json(
            page, api_client, content_auth_token, template_id,
            lambda current: sum(
                1 for i in _all_items(current) if i.get("type") == "msoGroup"
            ) >= 1,
            description="28766: исходная группа создана",
            timeout_ms=20_000,
        )
        g1_id = next(
            int(i["id"]) for i in _all_items(persisted_g1) if i.get("type") == "msoGroup"
        )
        diag["checks"]["g1_id"] = g1_id
        g1_members = _recursive_members(persisted_g1, g1_id)
        diag["checks"]["g1_members"] = sorted(g1_members)
        assert g1_members == {3101, 3002}, f"28766: состав исходной группы: {g1_members}"
        page.screenshot(path=str(evidence_dir / "28766-1-group-created.png"))

        comment = "Комментарий исходной группы"
        group_for_comment = page.locator(
            f'#editorLayer #item_parent[data-id="{g1_id}"][data-type="msoGroup"]'
        )
        group_for_comment.click()
        comment_trigger = page.locator('[aria-label="Комментарий для ИИ объекта"]:visible')
        try:
            expect(comment_trigger).to_have_count(1, timeout=10_000)
            comment_trigger.click()
            comment_input = page.get_by_role("textbox", name="Текст комментария для ИИ объекта", exact=True)
            expect(comment_input).to_be_visible()
            comment_input.fill(comment)
            page.get_by_role("button", name="Сохранить комментарий", exact=True).click()
            saved_comment = wait_for_presentation_json(
                page, api_client, content_auth_token, template_id,
                lambda current: _ai_by_id(current).get(g1_id) == comment,
                description="UI комментарий группы сохранён до конверсии", timeout_ms=20_000,
            )
        except Exception as exc:
            diag["gaps"].append("BLOCKED_TEST_PRECONDITION: не подтверждено UI-сохранение комментария")
            raise RuntimeError("BLOCKED_TEST_PRECONDITION: UI комментарий не сохранён до преобразования") from exc
        diag["checks"]["ui_comment_saved"] = _ai_by_id(saved_comment).get(g1_id)

        g1_locator = page.locator(
            f'#editorLayer #item_parent[data-id="{g1_id}"][data-type="msoGroup"]'
        )
        expect(g1_locator).to_be_visible(timeout=15_000)
        g1_locator.click()
        selected_before = _selected_item_ids(page)
        diag["checks"]["selected_after_g1_click"] = selected_before
        if g1_id not in selected_before:
            g1_locator.click()
            selected_before = _selected_item_ids(page)
            diag["checks"]["selected_after_g1_reclick"] = selected_before
        assert g1_id in selected_before, f"28766: исходная группа не выбрана: {selected_before}"
        selected_two = []
        for attempt in range(1, 4):
            box_9002 = loc_9002.bounding_box()
            page.keyboard.down("Shift")
            page.mouse.click(
                box_9002["x"] + box_9002["width"] * 0.15,
                box_9002["y"] + box_9002["height"] * 0.15,
            )
            page.keyboard.up("Shift")
            page.wait_for_timeout(400)
            selected_two = _selected_item_ids(page)
            diag["checks"][f"selected_shift_attempt_{attempt}"] = selected_two
            if g1_id in selected_two and 9002 in selected_two:
                break
            if g1_id not in selected_two:
                g1_locator.click()
                page.wait_for_timeout(300)
        diag["checks"]["selected_before_create"] = selected_two
        page.screenshot(path=str(evidence_dir / "28766-2-selection.png"))
        assert g1_id in selected_two and 9002 in selected_two, (
            f"28766: не выбраны группа и опорный текст после 3 попыток: {selected_two}"
        )

        diag["payload_before_create"] = get_presentation_json(
            api_client, content_auth_token, template_id)
        if _ai_by_id(diag["payload_before_create"]).get(g1_id) != comment:
            raise RuntimeError("BLOCKED_TEST_PRECONDITION: комментарий отсутствует непосредственно перед конверсией")
        diag["checks"]["create_button_count"] = page.get_by_role(
            "button", name="Создать Смарт-объект"
        ).count()
        create_smart_object = resolve_actionable(
            page.get_by_role("button", name="Создать Смарт-объект"),
            description="Создать Смарт-объект",
        )
        create_smart_object.click()
        persisted = wait_for_presentation_json(
            page, api_client, content_auth_token, template_id,
            lambda current: _smart_object(current) is not None,
            description="28766: смарт-объект создан",
            timeout_ms=30_000,
        )
        diag["payload_after_create"] = persisted
        smart_id = int(_smart_object(persisted)["id"])
        diag["checks"]["smart_created_id"] = smart_id
        page.screenshot(path=str(evidence_dir / "28766-3-smart-created.png"))

        separate = resolve_actionable(
            page.locator('[aria-label="Разъединить Смарт-объект"]').first,
            description="Разъединить Смарт-объект",
        )
        separate.click()
        after = wait_for_presentation_json(
            page, api_client, content_auth_token, template_id,
            lambda current: _smart_object(current) is None,
            description="28766: смарт-оболочка удалена",
            timeout_ms=20_000,
        )
        page.screenshot(path=str(evidence_dir / "28766-4-separated.png"))
        diag["payload_after_separation"] = after

        # ПОЛНЫЙ структурный дамп до/после: id-неизменность НЕ является oracle —
        # смарт может клонировать элементы с новыми id; требование карточки —
        # группа (состав+содержимое) и комментарий сохранены.
        diag["checks"]["before_dump"] = [
            {
                "id": int(i["id"]), "type": i.get("type"),
                "group_id": i.get("groupId"),
                "ai": i.get("aiInstruction"),
                "text": "".join(_walk_text(i.get("value"))) if i.get("type") == "text" else None,
            }
            for i in _recursive_items(persisted)
        ]
        diag["checks"]["after_dump"] = [
            {
                "id": int(i["id"]), "type": i.get("type"),
                "group_id": i.get("groupId"),
                "ai": i.get("aiInstruction"),
                "text": "".join(_walk_text(i.get("value"))) if i.get("type") == "text" else None,
                "members": sorted(_recursive_members(after, int(i["id"])))
                if i.get("type") == "msoGroup" else None,
            }
            for i in _recursive_items(after)
        ]
        # контент-сопоставление: группа с комментарием и обоими текстами
        g1_after = next(
            (
                i for i in _recursive_items(after)
                if i.get("type") == "msoGroup"
                and i.get("aiInstruction") == "Комментарий исходной группы"
                and _group_texts(after, int(i["id"])) == sorted(["Вложенный текст", "Внешний текст"])
            ),
            None,
        )
        diag["checks"]["g1_after_match"] = g1_after is not None
        assert g1_after is not None, (
            "28766: группа с комментарием и исходным составом {3101,3002} не найдена после разделения"
        )
        texts_after_content = sorted(
            "".join(_walk_text(i.get("value")))
            for i in _recursive_items(after) if i.get("type") == "text"
        )
        diag["checks"]["texts_after_content"] = texts_after_content
        assert texts_after_content == sorted(["Внешний текст", "Опорный текст", "Вложенный текст"]), (
            f"28766: содержимое текстов изменилось: {texts_after_content}"
        )

        undo = page.get_by_role("button", name="Undo action", exact=True)
        redo = page.get_by_role("button", name="Redo action", exact=True)
        expect(undo).to_be_enabled(timeout=10_000)
        undo.click()
        after_undo = wait_for_presentation_json(
            page,
            api_client,
            content_auth_token,
            template_id,
            lambda current: _smart_object(current) is not None,
            description="28766: undo восстановил смарт-объект",
            timeout_ms=20_000,
        )
        assert any(
            item.get("type") == "msoGroup"
            and item.get("aiInstruction") == comment
            and _group_texts(after_undo, int(item["id"]))
            == sorted(["Вложенный текст", "Внешний текст"])
            for item in _recursive_items(after_undo)
        ), "28766: undo потерял вложенную группу или комментарий"
        diag["checks"]["undo_restored_smart_object"] = True

        expect(redo).to_be_enabled(timeout=10_000)
        redo.click()
        after_redo = wait_for_presentation_json(
            page,
            api_client,
            content_auth_token,
            template_id,
            lambda current: _smart_object(current) is None,
            description="28766: redo повторно разъединил смарт-объект",
            timeout_ms=20_000,
        )
        redone_group = next(
            (
                item
                for item in _recursive_items(after_redo)
                if item.get("type") == "msoGroup"
                and item.get("aiInstruction") == comment
                and _group_texts(after_redo, int(item["id"]))
                == sorted(["Вложенный текст", "Внешний текст"])
            ),
            None,
        )
        assert redone_group is not None, "28766: redo потерял вложенную группу или комментарий"
        diag["checks"]["redo_restored_separated_state"] = True
        page.screenshot(path=str(evidence_dir / "28766-5-undo-redo.png"))

        reference = next(
            item
            for item in _recursive_items(after_redo)
            if item.get("type") == "text"
            and "".join(_walk_text(item.get("value"))) == "Опорный текст"
        )
        redone_group_id = int(redone_group["id"])
        reference_id = int(reference["id"])
        group_locator = page.locator(
            f'#editorLayer #item_parent[data-id="{redone_group_id}"][data-type="msoGroup"]'
        )
        reference_locator = page.locator(
            f'#editorLayer #item_parent[data-id="{reference_id}"][data-type="text"]'
        )
        expect(group_locator).to_be_visible(timeout=15_000)
        expect(reference_locator).to_be_visible(timeout=15_000)
        group_locator.click()
        reference_locator.click(modifiers=["Shift"])
        selected_for_repeat = _selected_item_ids(page)
        assert {redone_group_id, reference_id}.issubset(selected_for_repeat), (
            f"28766: элементы не выбраны для повторной конверсии: {selected_for_repeat}"
        )
        resolve_actionable(
            page.get_by_role("button", name="Создать Смарт-объект"),
            description="повторно создать Смарт-объект",
        ).click()
        wait_for_presentation_json(
            page,
            api_client,
            content_auth_token,
            template_id,
            lambda current: _smart_object(current) is not None,
            description="28766: повторная конверсия создала смарт-объект",
            timeout_ms=30_000,
        )
        resolve_actionable(
            page.locator('[aria-label="Разъединить Смарт-объект"]').first,
            description="повторно разъединить Смарт-объект",
        ).click()
        after_repeat = wait_for_presentation_json(
            page,
            api_client,
            content_auth_token,
            template_id,
            lambda current: _smart_object(current) is None,
            description="28766: повторно созданный смарт-объект разъединён",
            timeout_ms=20_000,
        )
        assert any(
            item.get("type") == "msoGroup"
            and item.get("aiInstruction") == comment
            and _group_texts(after_repeat, int(item["id"]))
            == sorted(["Вложенный текст", "Внешний текст"])
            for item in _recursive_items(after_repeat)
        ), "28766: повторная конверсия потеряла группу или комментарий"
        diag["checks"]["repeat_conversion_preserved_group"] = True
        page.screenshot(path=str(evidence_dir / "28766-6-repeat-conversion.png"))

        # ID могут измениться при клонировании: сопоставление по составу и комментарию.
        failures, console = _open_template(page, ui_base_url, template_id)
        reopened = get_presentation_json(api_client, content_auth_token, template_id)
        assert _smart_object(reopened) is None, "28766: смарт-оболочка вернулась после reopen"
        reopened_group = next((i for i in _recursive_items(reopened)
            if i.get("type") == "msoGroup" and i.get("aiInstruction") == comment
            and _group_texts(reopened, int(i["id"])) == sorted(["Вложенный текст", "Внешний текст"])), None)
        assert reopened_group is not None, "28766: группа/комментарий не сохранились после reopen"
        page.locator(f'#editorLayer #item_parent[data-id="{reopened_group["id"]}"]').click()
        page.locator('[aria-label="Комментарий для ИИ объекта"]:visible').click()
        expect(page.locator('[data-ai-comment-card="saved"]:visible')).to_contain_text(comment)
        page.get_by_role("button", name="Редактировать комментарий", exact=True).click()
        reopened_comment_input = page.get_by_role("textbox", name="Текст комментария для ИИ объекта", exact=True)
        expect(reopened_comment_input).to_have_value(comment)
        diag["checks"]["ui_ai_value_after_reopen"] = reopened_comment_input.input_value()
        assert sorted("".join(_walk_text(i.get("value"))) for i in _recursive_items(reopened) if i.get("type") == "text") == texts_after_content
        assert_editor_health(page, failures, console)
        diag["outcome"] = "PASS"
    except Exception as exc:
        diag["outcome"] = "ERROR"
        diag["error"] = f"{type(exc).__name__}: {exc}"[:300]
        try:
            page.screenshot(path=str(evidence_dir / "28766-failure.png"))
        except Exception:
            pass
        raise
    finally:
        try:
            diag["last_payload"] = get_presentation_json(
                api_client, content_auth_token, template_id
            )
        except Exception as exc:
            diag["last_payload_error"] = f"{type(exc).__name__}"
        (evidence_dir / "separation-runtime.json").write_text(
            _json.dumps(diag, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        page.goto("about:blank")


@pytest.mark.ui
def test_smart_object_separation_preserves_deep_group_nesting(
    content_authed_page: Page,
    ui_base_url: str,
    api_client,
    content_auth_token,
    content_disposable_template: int,
):
    """28766: разъединение сохраняет два уровня вложенных групп после reopen."""
    import copy
    import os
    import pathlib

    template_id = content_disposable_template
    page = content_authed_page
    evidence_dir = pathlib.Path(
        os.environ.get("SLIDER_QA_EVIDENCE_DIR", "test-results/smart-separation")
    )
    evidence_dir.mkdir(parents=True, exist_ok=True)

    payload = get_presentation_json(api_client, content_auth_token, template_id)
    slide = payload["slides"][0]
    seeds = [item for item in _all_items(payload) if item.get("type") == "text"]
    if seeds:
        seed = seeds[0]
    else:
        from tests.ui.helpers.presentation_fixtures import _text_item

        seed = _text_item()

    def make_text(item_id: int, left: int, top: int, text: str) -> dict:
        item = copy.deepcopy(seed)
        item.update(
            {
                "id": item_id,
                "type": "text",
                "slideId": slide["id"],
                "left": left,
                "top": top,
                "width": 220,
                "height": 50,
                "groupId": None,
                "parentId": None,
                "value": [
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": text}],
                    }
                ],
            }
        )
        item.pop("smartRepeat", None)
        return item

    slide["items"] = [
        make_text(4101, 260, 420, "Внутренний A"),
        make_text(4102, 580, 420, "Внутренний B"),
        make_text(4103, 900, 420, "Средний текст"),
        make_text(4900, 1260, 420, "Опорный текст"),
    ]
    slide["itemCount"] = 4
    slide["maxLayer"] = 4
    payload["slides"] = [slide]
    payload["isTemplate"] = True
    set_presentation_json(api_client, content_auth_token, template_id, payload)

    failures, console = _open_template(page, ui_base_url, template_id)
    inner_a = page.locator('#editorLayer #item_parent[data-id="4101"][data-type="text"]')
    inner_b = page.locator('#editorLayer #item_parent[data-id="4102"][data-type="text"]')
    middle = page.locator('#editorLayer #item_parent[data-id="4103"][data-type="text"]')
    reference = page.locator('#editorLayer #item_parent[data-id="4900"][data-type="text"]')
    expect(inner_a).to_be_visible(timeout=15_000)
    selected_inner = _select_pair(page, inner_a, 4101, inner_b, 4102)
    assert {4101, 4102}.issubset(selected_inner), (
        f"28766: не выбраны элементы внутренней группы: {selected_inner}"
    )
    group_button = page.locator(
        '#editContent[class*="option"]:has(> svg > path[d^="M10.5 5C11.3284 5 12 5.67157 12 6.5"])'
    ).first
    resolve_actionable(group_button, description="создать внутреннюю группу").click()
    inner_state = wait_for_presentation_json(
        page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: any(
            item.get("type") == "msoGroup"
            and _recursive_members(current, int(item["id"])) == {4101, 4102}
            for item in _recursive_items(current)
        ),
        description="28766: внутренняя группа создана",
        timeout_ms=20_000,
    )
    inner_group = next(
        item
        for item in _recursive_items(inner_state)
        if item.get("type") == "msoGroup"
        and _recursive_members(inner_state, int(item["id"])) == {4101, 4102}
    )
    inner_group_id = int(inner_group["id"])

    inner_group_locator = page.locator(
        f'#editorLayer #item_parent[data-id="{inner_group_id}"][data-type="msoGroup"]'
    )
    selected_outer = _select_pair(page, inner_group_locator, inner_group_id, middle, 4103)
    assert {inner_group_id, 4103}.issubset(selected_outer), (
        f"28766: не выбраны элементы внешней группы: {selected_outer}"
    )
    resolve_actionable(group_button, description="создать внешнюю группу").click()
    outer_state = wait_for_presentation_json(
        page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: any(
            item.get("type") == "msoGroup"
            and _group_subtree_texts(item)
            == sorted(["Внутренний A", "Внутренний B", "Средний текст"])
            for item in _recursive_items(current)
        ),
        description="28766: внешняя группа создана",
        timeout_ms=20_000,
    )
    outer_group = next(
        item
        for item in _recursive_items(outer_state)
        if item.get("type") == "msoGroup"
        and _group_subtree_texts(item)
        == sorted(["Внутренний A", "Внутренний B", "Средний текст"])
    )
    outer_group_id = int(outer_group["id"])

    outer_group_locator = page.locator(
        f'#editorLayer #item_parent[data-id="{outer_group_id}"][data-type="msoGroup"]'
    )
    selected_smart = _select_pair(page, outer_group_locator, outer_group_id, reference, 4900)
    assert {outer_group_id, 4900}.issubset(selected_smart), (
        f"28766: не выбраны элементы глубоко вложенного смарт-объекта: {selected_smart}"
    )
    resolve_actionable(
        page.get_by_role("button", name="Создать Смарт-объект"),
        description="создать смарт-объект с глубокой вложенностью",
    ).click()
    wait_for_presentation_json(
        page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: _smart_object(current) is not None,
        description="28766: глубоко вложенный смарт-объект создан",
        timeout_ms=30_000,
    )
    resolve_actionable(
        page.locator('[aria-label="Разъединить Смарт-объект"]').first,
        description="разъединить глубоко вложенный смарт-объект",
    ).click()
    separated = wait_for_presentation_json(
        page,
        api_client,
        content_auth_token,
        template_id,
        lambda current: _smart_object(current) is None,
        description="28766: глубоко вложенный смарт-объект разъединён",
        timeout_ms=20_000,
    )

    def preserved_two_levels(current: dict) -> bool:
        for outer in _recursive_items(current):
            if outer.get("type") != "msoGroup" or _group_subtree_texts(outer) != sorted(
                ["Внутренний A", "Внутренний B", "Средний текст"]
            ):
                continue
            nested_groups = [
                child
                for child in outer.get("shape_container", [])
                if isinstance(child, dict) and child.get("type") == "msoGroup"
            ]
            if any(
                _group_subtree_texts(group) == sorted(["Внутренний A", "Внутренний B"])
                for group in nested_groups
            ):
                return True
        return False

    assert preserved_two_levels(separated), "28766: разъединение разрушило один из уровней групп"
    page.screenshot(path=str(evidence_dir / "28766-7-deep-nesting-separated.png"))

    failures, console = _open_template(page, ui_base_url, template_id)
    reopened = get_presentation_json(api_client, content_auth_token, template_id)
    assert _smart_object(reopened) is None
    assert preserved_two_levels(reopened), "28766: глубокая вложенность не сохранилась после reopen"
    assert_editor_health(page, failures, console)
    page.screenshot(path=str(evidence_dir / "28766-8-deep-nesting-reopened.png"))
    page.goto("about:blank")
