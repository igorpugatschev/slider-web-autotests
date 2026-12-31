"""Dedicated AI test layer for Editor and Dashboard.

AI checks are intentionally separated from the default Editor UI gate because
they depend on provider availability and eventually need their own
semantic-quality evaluation rules.

Layer policy:
- transport smoke is automatable: request is sent, response returns, no 5xx,
  no critical console errors;
- response quality is a separate manual-or-eval layer, not part of
  stable CSS/XPath or content creation gates.
"""

import json
import os
import pathlib
import re

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    _dashboard_presentation_ids,
    assert_editor_health,
    click_content_tool,
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    open_editor,
    wait_for_presentation_json,
)


RUN_AI_QUALITY_TESTS = os.getenv("RUN_AI_QUALITY_TESTS") == "1"
LEGACY_AI_TEMPLATE_ID = 660
LEGACY_AI_TEMPLATE_PRESENTATION_ID = 13394

AI_RESPONSE_URL_PARTS = (
    # services/gigachat/gigachat.js использует /ai/v1/llm как канонический путь.
    "/ai/v1/llm",
    "/api/slider_ai",
    "/api/v2/gigachat",
    "/api-llm/v1/chat/completions",
    "/ai/v3/gigachat",
    "/ai/v4/gigachat",
    "/api/v1/yandex_art/generate",
    "/api/v2/yandex_art/generate",
)


@pytest.fixture(scope="function")
def editor_ai_presentation(api_client, auth_token) -> int:
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


def _open_ai_editor(page: Page, ui_base_url, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


def _assert_ai_response_ok(response) -> None:
    assert response.status < 400, (
        f"AI-запрос отправлен, но backend/provider вернул ошибку "
        f"{response.status}: {response.url}"
    )


def _document_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_document_text(item) for item in value)
    if isinstance(value, dict):
        return str(value.get("text", "")) + _document_text(value.get("content", []))
    return ""


def _generated_text_items(payload: dict) -> list[dict]:
    return [
        item
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
        if item.get("type") == "text"
    ]


def _generated_template_text_is_complete(payload: dict) -> bool:
    items = _generated_text_items(payload)
    if len(payload.get("slides", [])) < 2 or not items:
        return False
    return all(
        item.get("isTextToLorem") == "original"
        or (
            bool(_document_text(item.get("value")).strip())
            and _document_text(item.get("value")).strip() != "Введите текст"
        )
        for item in items
    )


def _assert_generated_text_geometry(payload: dict) -> None:
    """Проверить legacy-template geometry без pixel-perfect допусков."""
    overlaps: list[dict] = []
    invalid_bounds: list[dict] = []
    for slide in payload.get("slides", []):
        text_items = [
            item
            for item in slide.get("items", [])
            if item.get("type") == "text"
            and _document_text(item.get("value")).strip()
        ]
        for item in text_items:
            geometry = {
                key: float(item.get(key) or 0)
                for key in ("left", "top", "width", "height")
            }
            if (
                geometry["left"] < 0
                or geometry["top"] < 0
                or geometry["width"] <= 0
                or geometry["height"] <= 0
                or geometry["left"] + geometry["width"] > 1922
                or geometry["top"] + geometry["height"] > 1082
            ):
                invalid_bounds.append(
                    {"slide": slide.get("id"), "item": item.get("id"), **geometry}
                )
        for index, first in enumerate(text_items):
            for second in text_items[index + 1 :]:
                overlap_width = max(
                    0,
                    min(
                        float(first.get("left") or 0) + float(first.get("width") or 0),
                        float(second.get("left") or 0) + float(second.get("width") or 0),
                    )
                    - max(float(first.get("left") or 0), float(second.get("left") or 0)),
                )
                overlap_height = max(
                    0,
                    min(
                        float(first.get("top") or 0) + float(first.get("height") or 0),
                        float(second.get("top") or 0) + float(second.get("height") or 0),
                    )
                    - max(float(first.get("top") or 0), float(second.get("top") or 0)),
                )
                if overlap_width * overlap_height > 4:
                    overlaps.append(
                        {
                            "slide": slide.get("id"),
                            "first": first.get("id"),
                            "second": second.get("id"),
                            "area": overlap_width * overlap_height,
                        }
                    )
    assert not invalid_bounds, f"Текст вышел за bounds слайда: {invalid_bounds}"
    assert not overlaps, f"Текстовые блоки legacy-шаблона пересекаются: {overlaps}"


@allure.feature("Editor and Dashboard AI layer")
@allure.story("AI-LAYER-000: Dashboard structure request transport smoke")
@pytest.mark.ai
@pytest.mark.ai_transport
def test_dashboard_ai_structure_request_transport_smoke(
    authed_page: Page, ui_base_url, authed_devtools_diagnostics
):
    failures: list[str] = []
    console: list[str] = []
    authed_page.on(
        "response",
        lambda response: failures.append(f"{response.status} {response.url}")
        if response.status >= 500
        else None,
    )
    authed_page.on(
        "console",
        lambda message: console.append(message.text) if message.type == "error" else None,
    )

    response = authed_page.goto(f"{ui_base_url}/dashboard/create_ai", wait_until="domcontentloaded")
    assert response is not None and response.status == 200

    prompt = authed_page.locator("textarea#editContent")
    expect(prompt).to_be_visible(timeout=20_000)
    prompt.fill("QA smoke: создай короткую структуру презентации про регрессионное тестирование")

    submit = authed_page.locator("#guide-create-presentation-btn")
    expect(submit).to_be_enabled(timeout=10_000)
    with authed_page.expect_response(
        lambda response: response.request.method == "POST"
        and any(part in response.url for part in AI_RESPONSE_URL_PARTS),
        timeout=120_000,
    ) as response_info:
        submit.click()

    _assert_ai_response_ok(response_info.value)
    assert not failures, f"5xx во время Dashboard AI smoke: {failures}"
    assert not console, f"console.error во время Dashboard AI smoke: {console}"
    assert authed_page.locator("body").inner_text(timeout=10_000).strip(), "Страница стала пустой"
    authed_devtools_diagnostics.capture_metrics()


@allure.feature("Editor and Dashboard AI layer")
@allure.story("AI-LAYER-001: Editor AI request transport smoke")
@pytest.mark.ai
@pytest.mark.ai_transport
def test_editor_ai_text_request_transport_smoke(
    authed_page: Page, ui_base_url, editor_ai_presentation, authed_devtools_diagnostics
):
    failures, console = _open_ai_editor(authed_page, ui_base_url, editor_ai_presentation)

    click_content_tool(authed_page, "text")
    prompt = authed_page.locator('textarea[placeholder="Введите запрос..."]')
    expect(prompt).to_be_visible(timeout=10_000)
    prompt.fill("QA smoke: верни короткий ответ")

    send_button = authed_page.locator('[class*="search_button"]')
    expect(send_button).to_be_visible(timeout=10_000)
    with authed_page.expect_response(
        lambda response: response.request.method == "POST"
        and any(part in response.url for part in AI_RESPONSE_URL_PARTS),
        timeout=90_000,
    ) as response_info:
        send_button.click()

    _assert_ai_response_ok(response_info.value)
    assert_editor_health(authed_page, failures, console)
    authed_devtools_diagnostics.capture_metrics()


@allure.feature("Editor and Dashboard AI layer")
@allure.story("EDIT-AI-CONTRACT: explicit quoted image text reaches Yandex Art unchanged")
@pytest.mark.ai
@pytest.mark.ai_transport
def test_editor_ai_image_request_preserves_explicit_quoted_text(
    authed_page: Page, ui_base_url, editor_ai_presentation, authed_devtools_diagnostics
):
    failures, console = _open_ai_editor(authed_page, ui_base_url, editor_ai_presentation)

    click_content_tool(authed_page, "media")
    prompt = authed_page.locator('textarea#editContent[placeholder="Введите запрос..."]')
    expect(prompt).to_be_visible(timeout=10_000)
    requested_text = 'Тестовая надпись'
    prompt_text = f'Нарисуй лаконичную иллюстрацию с надписью "{requested_text}".'
    prompt.fill(prompt_text)

    send_button = authed_page.locator('[class*="search_button"]')
    expect(send_button).to_be_visible(timeout=10_000)
    with authed_page.expect_response(
        lambda response: response.request.method == "POST"
        and any(
            route in response.url
            for route in ("/api/v1/yandex_art/generate", "/api/v2/yandex_art/generate")
        ),
        timeout=120_000,
    ) as response_info:
        send_button.click()

    response = response_info.value
    _assert_ai_response_ok(response)
    payload = response.request.post_data_json
    messages = payload.get("messages") if isinstance(payload, dict) else None
    assert isinstance(messages, list) and messages, f"В Yandex Art не передан messages: {payload}"
    # 28596-mr1: явный запрос через поповер уходит СЦЕНОЙ (prepareImageScenePrompt),
    # надпись из кавычек обязана сохраниться внутри сцены (IMAGE_SCENE_RULES),
    # дословная отправка сырого промпта больше не контракт.
    final_text = messages[0].get("text", "")
    assert final_text.startswith("Отдельная иллюстрация."), (
        f"ожидался scene-промпт 28596, получено: {str(final_text)[:200]}"
    )
    # Требование задачи: явно запрошенная надпись «Тестовая надпись» должна
    # дойти до генератора изображений; стиль кавычек (« » vs ") — нормализация.
    assert requested_text in final_text, (
        f"явно запрошенная надпись потеряна в сцене: {str(final_text)[:300]}"
    )
    assert_editor_health(authed_page, failures, console)
    authed_devtools_diagnostics.capture_metrics()


@allure.feature("Editor and Dashboard AI layer")
@allure.story(
    "EDIT-AI-CONTRACT: ready template fills through clean textless scene prompts (issue 28596)"
)
@pytest.mark.ai
@pytest.mark.ai_transport
def test_dashboard_ai_automatic_image_prompt_uses_illustration_contract(
    authed_page: Page,
    ui_base_url,
    api_client,
    auth_token,
    authed_devtools_diagnostics,
):
    generated_presentation_id: int | None = None
    try:
        response = authed_page.goto(
            f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded"
        )
        assert response is not None and response.status == 200
        authed_page.wait_for_load_state("networkidle", timeout=20_000)
        create_ai_card = authed_page.get_by_role(
            "button",
            name="Создать с ИИ Создать презентацию с помощью ИИ",
            exact=True,
        )
        expect(create_ai_card).to_be_visible(timeout=20_000)
        create_ai_card.click()
        iframe = authed_page.locator('iframe[src*="/dashboard/create_ai"]')
        expect(iframe).to_be_attached(timeout=10_000)
        ai_form = iframe.content_frame

        prompt = ai_form.locator("textarea#editContent")
        expect(prompt).to_be_visible(timeout=60_000)  # стенд часто медленный
        prompt.fill(
            "Создай презентацию из двух слайдов о регрессионном тестировании. "
            "На втором слайде покажи иллюстрацию команды тестировщиков без надписей."
        )
        picture_mode = ai_form.locator("#guide-create-presentation-picture").get_by_text(
            re.compile(r"^(?:ИИ|Ai)$")
        )
        expect(picture_mode).to_be_visible(timeout=10_000)
        picture_mode.click()

        structure = ai_form.locator("#guide-create-presentation-btn")
        expect(structure).to_be_enabled(timeout=10_000)
        structure.click()

        choose_template = ai_form.get_by_role("button", name="Выбрать шаблон")
        expect(choose_template).to_be_visible(timeout=180_000)
        choose_template.click()
        ready_templates = authed_page.get_by_text("Готовые шаблоны", exact=True)
        expect(ready_templates).to_be_visible(timeout=20_000)
        ready_templates.click()

        create = authed_page.get_by_text("Создать презентацию", exact=True).filter(visible=True)
        expect(create).to_have_count(1)
        expect(create).to_be_visible(timeout=180_000)
        expect(create).to_be_enabled(timeout=180_000)
        with authed_page.expect_response(
            lambda candidate: candidate.request.method == "POST"
            and any(
                route in candidate.url
                for route in ("/api/v1/yandex_art/generate", "/api/v2/yandex_art/generate")
            ),
            timeout=600_000,  # генерация медленная: редактор открывается на T+4:40 (метки 28.09)
        ) as image_response:
            create.click()

        provider_response = image_response.value
        _assert_ai_response_ok(provider_response)
        payload = provider_response.request.post_data_json
        messages = payload.get("messages") if isinstance(payload, dict) else None
        assert isinstance(messages, list) and messages, f"В Yandex Art не передан messages: {payload}"
        image_prompt = messages[0].get("text", "")
        assert len(image_prompt) <= 500
        # Контракт 28596 (prepareImageScenePrompt → generateImageScenePrompt):
        # автоматический промпт — визуальная сцена с финальной инструкцией о
        # чистых поверхностях без букв; метаданные слайда (контекст по ролям
        # карточки) в промпт больше не попадают; лимит длины сохранён.
        assert image_prompt.startswith("Отдельная иллюстрация.")
        assert "Все поверхности чистые, без букв, цифр и псевдотекста" in image_prompt
        assert "Без текста и надписей, кроме явно запрошенных" in image_prompt
        assert not any(
            label in image_prompt
            for label in (
                "Заголовок карточки:",
                "Основной текст карточки:",
                "Контекст карточки:",
                "Заголовок слайда:",
                "Тема слайда:",
            )
        ), f"Сценовый промпт не должен содержать метаданные слайда: {image_prompt}"
        assert 'презентация "' not in image_prompt.lower()
        assert 'слайд "' not in image_prompt.lower()

        evidence_dir = os.environ.get("SLIDER_AI_EVIDENCE_DIR")
        if evidence_dir:
            os.makedirs(evidence_dir, exist_ok=True)
            with open(
                os.path.join(evidence_dir, "yandex_art_scene_prompt.txt"), "w", encoding="utf-8"
            ) as fh:
                fh.write(image_prompt)

        authed_page.wait_for_url(re.compile(r"presentation_id=\d+"), timeout=120_000)
        match = re.search(r"presentation_id=(\d+)", authed_page.url)
        assert match is not None
        generated_presentation_id = int(match.group(1))
        generated = wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            generated_presentation_id,
            _generated_template_text_is_complete,
            description="все генерируемые текстовые блоки шаблона заполнены",
            timeout_ms=120_000,
        )
        text_items = _generated_text_items(generated)
        assert text_items
        assert all(
            item.get("isTextToLorem") == "original"
            or _document_text(item.get("value")).strip() != "Введите текст"
            for item in text_items
        )
        authed_devtools_diagnostics.capture_metrics()
    finally:
        if generated_presentation_id is not None:
            delete_presentation(api_client, auth_token, generated_presentation_id)


@allure.feature("Editor and Dashboard AI layer")
@allure.story("BUG-28564: AI generation from legacy template keeps text geometry")
@pytest.mark.ai
@pytest.mark.ai_transport
def test_dashboard_ai_legacy_template_text_geometry_survives_generation_and_reload(
    authed_page: Page,
    ui_base_url,
    api_client,
    auth_token,
):
    generated_presentation_id: int | None = None
    try:
        authed_page.goto(
            f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded"
        )
        authed_page.wait_for_load_state("networkidle", timeout=20_000)
        expect(
            authed_page.get_by_role("heading", name="Презентации").first
        ).to_be_visible(timeout=20_000)
        create_ai_card = authed_page.get_by_role(
            "button",
            name="Создать с ИИ Создать презентацию с помощью ИИ",
            exact=True,
        )
        expect(create_ai_card).to_be_visible(timeout=20_000)
        create_ai_card.click()
        iframe = authed_page.locator(
            'iframe[src*="/dashboard/create_ai"]'
        )
        expect(iframe).to_be_attached(timeout=20_000)
        ai_form = iframe.content_frame
        prompt = ai_form.locator("textarea#editContent")
        expect(prompt).to_be_visible(timeout=60_000)  # стенд часто медленный
        prompt.fill(
            "Создай презентацию из двух слайдов о тестировании интерфейсов: "
            "титульный слайд и слайд с тремя краткими правилами проверки."
        )
        no_images = ai_form.locator(
            "#guide-create-presentation-picture"
        ).get_by_text("Нет", exact=True)
        expect(no_images).to_be_visible(timeout=10_000)
        no_images.click()
        structure = ai_form.locator("#guide-create-presentation-btn")
        expect(structure).to_be_enabled(timeout=10_000)
        structure.click()

        choose_template = ai_form.get_by_role("button", name="Выбрать шаблон")
        expect(choose_template).to_be_visible(timeout=180_000)
        choose_template.click()
        ready_templates = authed_page.get_by_text("Готовые шаблоны", exact=True)
        expect(ready_templates).to_be_visible(timeout=20_000)
        ready_templates.click()

        selected_template = authed_page.locator(
            f'a[href*="presentation_id={LEGACY_AI_TEMPLATE_PRESENTATION_ID}"]'
        ).filter(has_text="Создать презентацию")
        expect(selected_template).to_be_visible(timeout=30_000)
        href = selected_template.get_attribute("href") or ""
        assert f"presentation_id={LEGACY_AI_TEMPLATE_PRESENTATION_ID}" in href
        # Exact source presentation в href является runtime receipt выбора
        # template 660 и не зависит от Next/Image URL rewriting.
        expect(selected_template).to_have_attribute(
            "href",
            re.compile(
                rf"presentation_id={LEGACY_AI_TEMPLATE_PRESENTATION_ID}(?:&|$)"
            ),
            timeout=30_000,
        )
        expect(selected_template).to_be_enabled(timeout=30_000)
        selected_template.click()

        authed_page.wait_for_url(
            lambda url: (
                (match := re.search(r"presentation_id=(\d+)", str(url))) is not None
                and int(match.group(1)) != LEGACY_AI_TEMPLATE_PRESENTATION_ID
            ),
            timeout=180_000,
        )
        match = re.search(r"presentation_id=(\d+)", authed_page.url)
        assert match is not None
        generated_presentation_id = int(match.group(1))
        generated = wait_for_presentation_json(
            authed_page,
            api_client,
            auth_token,
            generated_presentation_id,
            _generated_template_text_is_complete,
            description="legacy AI presentation получила заполненные text blocks",
            timeout_ms=180_000,
        )
        _assert_generated_text_geometry(generated)

        expect(authed_page.locator("#editorLayer")).to_be_visible(timeout=60_000)
        overflow = authed_page.locator(
            '#editorLayer [role="textbox"][data-text-id]'
        ).evaluate_all(
            """elements => elements.map((element) => ({
                id: element.getAttribute('data-text-id'),
                scrollWidth: element.scrollWidth,
                clientWidth: element.clientWidth,
                scrollHeight: element.scrollHeight,
                clientHeight: element.clientHeight,
            })).filter((item) =>
                item.scrollWidth > item.clientWidth + 2
                || item.scrollHeight > item.clientHeight + 2
            )"""
        )
        assert not overflow, f"Сгенерированный текст не помещается в блок: {overflow}"

        authed_page.reload(wait_until="domcontentloaded")
        expect(authed_page.locator("#editorLayer")).to_be_visible(timeout=60_000)
        persisted = get_presentation_json(
            api_client, auth_token, generated_presentation_id
        )
        _assert_generated_text_geometry(persisted)
    finally:
        if generated_presentation_id is not None:
            delete_presentation(api_client, auth_token, generated_presentation_id)


@allure.feature("Editor and Dashboard AI layer")
@allure.story("AI-LAYER-002: AI response quality evaluation placeholder")
@pytest.mark.ai
@pytest.mark.ai_quality
@pytest.mark.skipif(
    not RUN_AI_QUALITY_TESTS,
    reason="AI quality layer требует отдельной методики оценки: включить RUN_AI_QUALITY_TESTS=1",
)
def test_ai_response_quality_layer_is_explicitly_separate():
    pytest.skip(
        "Качество AI-ответов проверяется отдельным слоем: tests/ai_quality "
        "(rubric, fixtures и thresholds — config/ai_quality, docs/ai-quality-layer.md)."
    )


# --- 28836 task-owned diagnostics (evidence-only, default-deny cleanup) --------
#
# Contract for these probes:
#   * diagnostics only, they never assert product behaviour;
#   * cleanup is default-deny and deletes only a proven NEW owned presentation of
#     the current run (owned delta captured before the click); retained QA copies,
#     source templates, pre-existing and arbitrary IDs are always blocked;
#   * a probe error is written to evidence and re-raised (never a false green);
#   * a requested-but-absent template fails fast instead of clicking an unrelated
#     card;
#   * the create action is resolved by exact presentation_id plus explicit
#     "Создать презентацию" text, never a substring match picked with .first;
#   * DTO counters use the smartRepeat predicate (nested msoGroup.shape_container,
#     smartRepeat.version == 1, non-empty patternCells) and the table predicate
#     (type == "table" OR type == "chart" with chartType == "table"); slides are
#     never summed with templateList, which duplicates the prefab.

_28836_EVIDENCE_DIR = pathlib.Path(
    "/Volumes/SliderCS/slider/slider-web-control-plane/.reports/context/28836"
)
_28836_PROTECTED_PRESENTATION_IDS = frozenset({4291, 4332, 4364, 4365, 15042, 15043})
_28836_PROTECTED_TEMPLATE_IDS = frozenset({436, 438, 439, 440, 995, 996})
_28836_UNKNOWN_OWNED = object()


def _28836_walk_items(node):
    found = []
    if isinstance(node, dict):
        if "id" in node and "type" in node:
            found.append(node)
        for value in node.values():
            found.extend(_28836_walk_items(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_28836_walk_items(value))
    return found


def _28836_smart_items(items):
    """Smart-repeat candidates: nested msoGroup + shape_container + version 1 + patternCells."""
    smart = []
    for item in items:
        repeat = item.get("smartRepeat")
        if (
            item.get("type") == "msoGroup"
            and isinstance(item.get("shape_container"), list)
            and isinstance(repeat, dict)
            and repeat.get("version") == 1
            and bool(repeat.get("patternCells"))
        ):
            smart.append(item)
    return smart


def _28836_table_items(items):
    """Table predicate: type table, or chart with chartType table."""
    return [
        item
        for item in items
        if item.get("type") == "table"
        or (item.get("type") == "chart" and item.get("chartType") == "table")
    ]


def _28836_item_scope(payload):
    """Top-level slide items only; templateList is not summed (it duplicates prefab)."""
    if isinstance(payload, dict) and isinstance(payload.get("slides"), list):
        return payload["slides"]
    return payload


def _28836_scan(payload):
    items = _28836_walk_items(_28836_item_scope(payload))
    smart = _28836_smart_items(items)
    return {
        "items": len(items),
        "smart_repeats": len(smart),
        "tables": len(_28836_table_items(items)),
        "texts": sum(1 for item in items if item.get("type") == "text"),
        "smart_detail": [
            {
                "id": item.get("id"),
                "source": (item.get("smartRepeat") or {}).get("source"),
                "cells": len((item.get("smartRepeat") or {}).get("cells") or []),
                "pattern_cells": len((item.get("smartRepeat") or {}).get("patternCells") or []),
                "live_cells": len((item.get("smartRepeat") or {}).get("liveCellIds") or []),
                "top": item.get("top"),
                "left": item.get("left"),
                "width": item.get("width"),
                "height": item.get("height"),
            }
            for item in smart
        ][:20],
    }


def _28836_scan_sections(payload):
    """Report slides and templateList separately; never summed together."""
    sections = {}
    if isinstance(payload, dict):
        for key in ("slides", "templateList"):
            value = payload.get(key)
            if isinstance(value, list):
                sections[key] = _28836_scan(value)
    return sections


def _28836_cleanup_decision(candidate_id, owned_before, owned_after):
    """Pure default-deny cleanup decision (offline-testable)."""
    if candidate_id is None:
        return "NO_DELETE_NO_CANDIDATE"
    if candidate_id in _28836_PROTECTED_PRESENTATION_IDS:
        return "BLOCKED_RETAINED"
    if candidate_id in _28836_PROTECTED_TEMPLATE_IDS:
        return "BLOCKED_SOURCE_TEMPLATE"
    if owned_before is None:
        return "BLOCKED_NO_BASELINE"
    if candidate_id in owned_before:
        return "BLOCKED_PREEXISTING"
    if owned_after is _28836_UNKNOWN_OWNED:
        return "NEEDS_READBACK"
    if owned_after is None or candidate_id not in owned_after:
        return "BLOCKED_NOT_OWNED"
    return "DELETED"


def _28836_cleanup_new_owned(api_client, auth_token, candidate_id, owned_before, result):
    """Delete only a proven NEW owned presentation; everything else is blocked."""
    receipt = {
        "candidate_id": candidate_id,
        "owned_before_count": len(owned_before) if owned_before is not None else None,
    }
    status = _28836_cleanup_decision(candidate_id, owned_before, _28836_UNKNOWN_OWNED)
    if status == "NEEDS_READBACK":
        try:
            owned_after = set(_dashboard_presentation_ids(api_client, auth_token, "my"))
        except Exception as exc:  # noqa: BLE001 - record the failure instead of raising
            status = "BLOCKED_READBACK_ERROR"
            receipt["error"] = type(exc).__name__
        else:
            receipt["owned_after_count"] = len(owned_after)
            status = _28836_cleanup_decision(candidate_id, owned_before, owned_after)
            if status == "DELETED":
                try:
                    delete_presentation(api_client, auth_token, candidate_id)
                except Exception as exc:  # noqa: BLE001
                    status = "DELETE_ERROR"
                    receipt["error"] = f"{type(exc).__name__}: {str(exc)[:150]}"
    receipt["status"] = status
    result.setdefault("cleanup_receipts", []).append(receipt)
    return receipt


def _28836_record_ai_requests(sink):
    def _record(request):
        if request.method != "POST":
            return
        url = request.url
        if not any(part in url for part in AI_RESPONSE_URL_PARTS):
            return
        try:
            body = request.post_data or ""
        except Exception:  # noqa: BLE001
            body = ""
        sink.append(
            {
                "url": url.split("?")[0][-60:],
                "body_len": len(body),
                "has_choose_library_icon": "choose_library_icon" in body,
                "has_available_files": "AVAILABLE_FILES" in body,
                "has_candidate_id": "candidateId" in body,
                "has_create_image_scene": "create_image_scene" in body,
            }
        )

    return _record


def _28836_open_ready_templates(page: Page, ui_base_url: str) -> None:
    """Drive the AI flow to the "Готовые шаблоны" list (read-only until a card is chosen)."""
    page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=20_000)
    create_ai_card = page.get_by_role(
        "button", name="Создать с ИИ Создать презентацию с помощью ИИ", exact=True
    )
    expect(create_ai_card).to_be_visible(timeout=20_000)
    create_ai_card.click()
    iframe = page.locator('iframe[src*="/dashboard/create_ai"]')
    expect(iframe).to_be_attached(timeout=20_000)
    ai_form = iframe.content_frame
    prompt = ai_form.locator("textarea#editContent")
    expect(prompt).to_be_visible(timeout=20_000)
    prompt.fill(
        "Создай презентацию про оплату и банковские карты: титульный слайд "
        "и слайд с тремя правилами безопасности платежей."
    )
    no_images = ai_form.locator("#guide-create-presentation-picture").get_by_text(
        "Нет", exact=True
    )
    expect(no_images).to_be_visible(timeout=10_000)
    no_images.click()
    structure = ai_form.locator("#guide-create-presentation-btn")
    expect(structure).to_be_enabled(timeout=10_000)
    structure.click()
    choose_template = ai_form.get_by_role("button", name="Выбрать шаблон")
    expect(choose_template).to_be_visible(timeout=180_000)
    choose_template.click()
    ready = page.get_by_text("Готовые шаблоны", exact=True)
    expect(ready).to_be_visible(timeout=20_000)
    ready.click()
    page.wait_for_timeout(3000)


def _28836_collect_ready_links(page: Page) -> list[dict]:
    """Inventory template cards with an EXACT presentation_id and their affordance."""
    links = page.locator('a[href*="presentation_id="]')
    entries = []
    for index in range(min(links.count(), 60)):
        link = links.nth(index)
        try:
            href = link.get_attribute("href") or ""
            text = (link.inner_text(timeout=2000) or "").strip()
        except Exception:  # noqa: BLE001 - a detached card is skipped, not fatal
            continue
        match = re.search(r"[?&]presentation_id=(\d+)(?:$|[&#])", href)
        entries.append(
            {
                "index": index,
                "presentation_id": int(match.group(1)) if match else None,
                "href_tail": href[-48:],
                "text": text[:60],
                "is_create": "Создать презентацию" in text,
            }
        )
    return entries


def _28836_public_inventory(entries):
    return [{key: value for key, value in entry.items() if key != "index"} for entry in entries]


def _28836_select_create_index(entries, wanted_id):
    """Pick the explicit create card by exact ID; fail fast when the wanted card is absent."""
    create_entries = [
        entry
        for entry in entries
        if entry["is_create"] and entry["presentation_id"] not in (None, 0)
    ]
    if wanted_id is not None:
        matches = [entry for entry in create_entries if entry["presentation_id"] == wanted_id]
        if not matches:
            raise AssertionError(
                f"Готовые шаблоны не содержат карточку 'Создать презентацию' для "
                f"presentation_id={wanted_id}; выбор постороннего шаблона запрещён"
            )
        return matches[0]
    usable = [
        entry
        for entry in create_entries
        if entry["presentation_id"] not in _28836_PROTECTED_PRESENTATION_IDS
    ]
    if not usable:
        raise AssertionError(
            "Среди готовых шаблонов нет карточки 'Создать презентацию' вне retained-копий: "
            "продолжение невозможно (BLOCKED_DATA)"
        )
    return usable[0]


def _28836_click_and_observe_generation(page: Page, chosen, timeout_seconds=180):
    """Click the chosen create card and observe whether a NEW presentation opens.

    A URL that still points at the template (edit_pres) means no generation and is
    never treated as a new owned output.
    """
    template_id = chosen["presentation_id"]
    page.locator('a[href*="presentation_id="]').nth(chosen["index"]).click()
    opened_id = None
    for _ in range(max(1, timeout_seconds)):
        match = re.search(r"presentation_id=(\d+)", page.url)
        if match:
            candidate = int(match.group(1))
            if candidate != template_id:
                opened_id = candidate
                break
            if "edit_pres" in page.url:
                break
        page.wait_for_timeout(1000)
    return {
        "template_id": template_id,
        "opened_id": opened_id,
        "open_mode": "generation" if opened_id is not None else "template_edit_no_generation",
    }


def _28836_read_template_scans(api_client, auth_token, entries):
    scans = []
    for entry in entries:
        template_id = entry["presentation_id"]
        if template_id in (None, 0):
            continue
        try:
            payload = get_presentation_json(api_client, auth_token, template_id)
        except Exception as exc:  # noqa: BLE001 - record per-template read failures
            scans.append(
                {"id": template_id, "error": f"{type(exc).__name__}: {str(exc)[:120]}"}
            )
            continue
        scan = _28836_scan(payload)
        scan["id"] = template_id
        scan["sections"] = _28836_scan_sections(payload)
        scans.append(scan)
    return scans


def _28836_run_generation_probe(
    authed_page: Page,
    ui_base_url,
    api_client,
    auth_token,
    wanted_id,
    *,
    evidence_name: str,
    screenshot_name: str,
) -> None:
    result: dict = {"diagnostics_only": True}
    failures: list[str] = []
    console: list[str] = []
    ai_requests: list[dict] = []
    owned_before = None
    generated_id = None
    probe_error = None

    authed_page.on("request", _28836_record_ai_requests(ai_requests))
    authed_page.on(
        "response",
        lambda response: failures.append(f"{response.status} {response.url}")
        if response.status >= 500
        else None,
    )
    authed_page.on(
        "console",
        lambda message: console.append(message.text) if message.type == "error" else None,
    )
    try:
        owned_before = set(_dashboard_presentation_ids(api_client, auth_token, "my"))
        result["owned_before_count"] = len(owned_before)
        _28836_open_ready_templates(authed_page, ui_base_url)
        entries = _28836_collect_ready_links(authed_page)
        result["template_inventory"] = _28836_public_inventory(entries)
        result["template_links_total"] = len(entries)
        result["template_links_creatable"] = sum(1 for entry in entries if entry["is_create"])
        scans = _28836_read_template_scans(api_client, auth_token, entries)
        result["template_scans"] = scans
        result["templates_with_smart_repeat"] = [
            scan["id"] for scan in scans if scan.get("smart_repeats")
        ]
        result["templates_with_tables"] = [scan["id"] for scan in scans if scan.get("tables")]
        result["wanted_template_id"] = wanted_id
        chosen = _28836_select_create_index(entries, wanted_id)
        result["chosen_template_id"] = chosen["presentation_id"]
        observation = _28836_click_and_observe_generation(authed_page, chosen)
        result.update(observation)
        opened_id = observation["opened_id"]
        if opened_id is not None:
            owned_after = set(_dashboard_presentation_ids(api_client, auth_token, "my"))
            new_owned = (
                opened_id in owned_after
                and opened_id not in owned_before
                and opened_id not in _28836_PROTECTED_PRESENTATION_IDS
            )
            result["new_owned_output"] = new_owned
            if new_owned:
                generated_id = opened_id
            authed_page.wait_for_timeout(8000)
            payload = get_presentation_json(api_client, auth_token, opened_id)
            result["opened_scan"] = _28836_scan(payload)
            result["scan_sections"] = _28836_scan_sections(payload)
    except Exception as exc:  # diagnostics: preserve evidence, then re-raise
        probe_error = exc
        result["probe_error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        try:
            result["final_url"] = authed_page.url
            result["frames"] = [frame.url for frame in authed_page.frames]
        except Exception:  # noqa: BLE001 - best-effort page diagnostics
            pass
        result["console_errors"] = console[-20:]
        result["http_failures"] = failures[-20:]
    finally:
        result["ai_request_count"] = len(ai_requests)
        result["ai_requests"] = ai_requests[-60:]
        result["ai_choose_library_icon_count"] = sum(
            1 for record in ai_requests if record["has_choose_library_icon"]
        )
        _28836_cleanup_new_owned(api_client, auth_token, generated_id, owned_before, result)
        _28836_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        authed_page.screenshot(path=str(_28836_EVIDENCE_DIR / screenshot_name))
        (_28836_EVIDENCE_DIR / evidence_name).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if probe_error is not None:
        raise probe_error
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor and Dashboard AI layer")
@allure.story("28836 diagnostics: ready-template inventory and generation observation")
@pytest.mark.ai
def test_28836_diag_ready_template_inventory_and_generation_probe(
    authed_page: Page,
    ui_base_url,
    api_client,
    auth_token,
):
    """Read-only inventory plus generic generation observation (diagnostics only)."""
    _28836_run_generation_probe(
        authed_page,
        ui_base_url,
        api_client,
        auth_token,
        wanted_id=None,
        evidence_name="diag-ready-templates.json",
        screenshot_name="diag-28836-templates.png",
    )


@allure.feature("Editor and Dashboard AI layer")
@allure.story("28836 diagnostics: targeted ready-template generation observation")
@pytest.mark.ai
def test_28836_diag_smart_template_probe(authed_page: Page, ui_base_url, api_client, auth_token):
    """Targeted generation observation for WAVE28836_TEMPLATE_ID; fail fast if absent."""
    override_raw = os.environ.get("WAVE28836_TEMPLATE_ID", "").strip()
    wanted_id = int(override_raw) if override_raw.isdigit() else None
    _28836_run_generation_probe(
        authed_page,
        ui_base_url,
        api_client,
        auth_token,
        wanted_id=wanted_id,
        evidence_name="diag-smart-templates.json",
        screenshot_name="diag-28836-smart.png",
    )


@allure.feature("Editor and Dashboard AI layer")
@allure.story("28836 diagnostics: retained QA copy read-only readback and editor reopen")
@pytest.mark.ai
def test_28836_diag_retained_copies_readback(
    authed_page: Page, ui_base_url, api_client, auth_token
):
    """Read-only: verify the retained QA copies exist on this environment and reopen
    in the editor. Never saves or deletes anything."""
    raw = os.environ.get("WAVE28836_READ_IDS", "15042,15043")
    ids = [int(part) for part in re.findall(r"\d+", raw)]
    result: dict = {
        "diagnostics_only": True,
        "test": "retained_copies_readback",
        "environment": ui_base_url,
        "ids": ids,
        "readback": [],
    }
    probe_error = None
    try:
        for presentation_id in ids:
            entry: dict = {"id": presentation_id}
            try:
                payload = get_presentation_json(api_client, auth_token, presentation_id)
            except Exception as exc:  # noqa: BLE001 - read-only availability probe
                entry["readable"] = False
                entry["error"] = f"{type(exc).__name__}: {str(exc)[:150]}"
            else:
                scan = _28836_scan(payload)
                entry["readable"] = True
                entry["name"] = payload.get("name") if isinstance(payload, dict) else None
                entry.update(
                    {key: scan[key] for key in ("items", "smart_repeats", "tables", "texts")}
                )
                entry["smart_detail"] = scan["smart_detail"]
                entry["sections"] = _28836_scan_sections(payload)
            result["readback"].append(entry)

        reopen_target = next(
            (entry["id"] for entry in result["readback"] if entry.get("readable")), None
        )
        if reopen_target is not None:
            authed_page.goto(
                f"{ui_base_url}/dashboard/edit_pres?presentation_id={reopen_target}",
                wait_until="domcontentloaded",
            )
            try:
                expect(authed_page.locator("#editorLayer")).to_be_visible(timeout=60_000)
            except Exception as exc:  # noqa: BLE001 - reopen failure is recorded evidence
                result["editor_reopen"] = {
                    "id": reopen_target,
                    "editor_visible": False,
                    "error": f"{type(exc).__name__}: {str(exc)[:150]}",
                    "final_url": authed_page.url,
                }
            else:
                result["editor_reopen"] = {"id": reopen_target, "editor_visible": True}
    except Exception as exc:  # diagnostics: preserve evidence, then re-raise
        probe_error = exc
        result["probe_error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    finally:
        _28836_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        authed_page.screenshot(path=str(_28836_EVIDENCE_DIR / "diag-28836-retained.png"))
        (_28836_EVIDENCE_DIR / "diag-retained-readback.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if probe_error is not None:
        raise probe_error
