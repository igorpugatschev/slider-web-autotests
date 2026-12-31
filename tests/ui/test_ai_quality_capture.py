"""Качество AI по реальным обменам Editor: лог LLM + сетевой перехват.

Слой не вызывает модель повторно: он читает встроенный лог LLM (`LlmLogDB`)
и сетевые ответы страницы, затем проверяет инварианты ответа. Legacy-вызовы
(`ai.slider-ai.ru`), которые панель логов не пишет, ловит сетевой канал.

Захват входит в stage-гейт: на stage он выполняется по умолчанию, для других
окружений нужен `RUN_AI_QUALITY_TESTS=1`.
"""

from __future__ import annotations

import json
import time

import allure
import pytest
from playwright.sync_api import Page, expect

from config.settings import BASE_URL, TEST_ENV
from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_content_tool,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
)
from utils.ai_quality import (
    ai_capture_enabled,
    capture_delta,
    capture_skip_reason,
    decode_entry_prompt,
    entry_flags,
    evaluate_invariants,
    load_thresholds,
    read_llm_entries,
    render_messages,
    response_text,
    summarize_capture,
    wait_for_llm_entries,
    write_capture_artifact,
)
from utils.ai_quality.capture import llm_log_status
from utils.ai_quality.network_capture import capture_ai_network

pytestmark = [
    pytest.mark.ai,
    pytest.mark.ai_quality,
]


@pytest.fixture(autouse=True)
def _require_capture_gate() -> None:
    if not ai_capture_enabled():
        pytest.skip(capture_skip_reason())


PROMPT_MARKER = "Опиши тремя предложениями преимущества облачного хранилища"
SLIDE_PROMPT_MARKER = "Слайд о преимуществах облачного резервного копирования"
IMAGE_PROMPT_MARKER = "Нарисуй закат над морем без текста"


def _open_editor_ai_menu(page: Page) -> None:
    ai_button = page.locator('button#guide-create-presentation[data-modal-type="ai"]')
    expect(ai_button).to_be_visible(timeout=10_000)
    ai_button.click()
    expect(page.locator("#choose_file_type")).to_be_visible(timeout=10_000)


def _wait_for_kind(page: Page, kind: str, before: list[dict], timeout_s: int = 120) -> list[dict]:
    """Дождаться записи лога нужного вида (`imagegen`) и вернуть свежие записи."""

    deadline = time.monotonic() + timeout_s
    fresh: list[dict] = []
    while time.monotonic() < deadline:
        fresh = capture_delta(before, read_llm_entries(page))
        if any(entry.get("kind") == kind for entry in fresh):
            return fresh
        page.wait_for_timeout(2_000)
    return fresh


@pytest.fixture
def capture_presentation(api_client, auth_token):
    """Одноразовая презентация: не трогает данные других тестов."""

    presentation_id = create_disposable_presentation(
        api_client, auth_token, title="QA AI capture"
    )
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id)


@allure.feature("AI quality")
@allure.story("AI-CAPTURE-001: встроенный лог LLM фиксирует реальный обмен Editor")
def test_editor_llm_log_captures_generation_exchange(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    capture_presentation: int,
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={capture_presentation}",
    )
    before = read_llm_entries(authed_page)

    with capture_ai_network(authed_page) as network:
        click_content_tool(authed_page, "text")
        prompt = authed_page.locator('textarea[placeholder="Введите запрос..."]')
        expect(prompt).to_be_visible(timeout=10_000)
        prompt.fill(PROMPT_MARKER)

        send_button = authed_page.locator('[class*="search_button"]')
        expect(send_button).to_be_visible(timeout=10_000)
        with authed_page.expect_response(
            lambda response: response.request.method == "POST"
            and "/ai/" in response.url,
            timeout=120_000,
        ) as response_info:
            send_button.click()
        assert response_info.value.status < 400, (
            f"AI-запрос завершился ошибкой {response_info.value.status}: {response_info.value.url}"
        )

        after = wait_for_llm_entries(
            authed_page, minimum=len(before) + 1, timeout_s=60
        )
        fresh = capture_delta(before, after)

    assert fresh, (
        "Встроенный лог LLM не зафиксировал обмен. "
        f"Состояние лога: {llm_log_status(authed_page)}"
    )

    entry = fresh[-1]
    flags = entry_flags(entry)
    assert not flags["error"], f"Захваченный обмен завершился ошибкой: {entry.get('status')}"
    assert not flags["max_tokens"], (
        "Ответ оборван по max_tokens: "
        f"out={entry.get('outTokens')} limit={(entry.get('body') or {}).get('max_tokens')}"
    )
    assert entry.get("model"), "В записи лога нет модели"
    assert int(entry.get("inTokens") or 0) > 0, "В записи лога нет входящих токенов"
    assert int(entry.get("outTokens") or 0) > 0, "В записи лога нет исходящих токенов"

    decoded = decode_entry_prompt(api_client, auth_token, entry)
    raw = render_messages(entry)
    assert PROMPT_MARKER in decoded or PROMPT_MARKER in raw, (
        "Промпт пользователя не найден в захваченном обмене: "
        f"decoded={decoded[:300]!r}, raw={raw[:300]!r}"
    )

    answer = response_text(entry)
    checks = [check.as_dict() for check in evaluate_invariants(["non_empty"], answer, thresholds=load_thresholds())]
    assert all(check["ok"] for check in checks), f"Ответ не прошёл инварианты: {checks}"

    summary = summarize_capture(fresh)
    assert summary["exchanges"] >= 1
    assert summary["errors"] == 0

    network_calls = [
        record for record in network.records if record.status < 400 and record.method == "POST"
    ]
    assert network_calls, (
        "Сетевой канал не увидел AI-запрос: "
        f"{[record.url for record in network.records]}"
    )

    artifact = write_capture_artifact(
        fresh,
        network.as_dicts(),
        environment={
            "test_env": TEST_ENV,
            "base_url": BASE_URL,
            "channel": "llm_log+network",
        },
        checks=checks,
    )
    document = json.loads(artifact.read_text(encoding="utf-8"))
    allure.attach(
        json.dumps(document["summary"], ensure_ascii=False, indent=2),
        name="ai-capture-summary",
        attachment_type=allure.attachment_type.JSON,
    )
    allure.attach(
        json.dumps(document["entries"][-1], ensure_ascii=False, indent=2),
        name="ai-capture-last-entry",
        attachment_type=allure.attachment_type.JSON,
    )

    assert_editor_health(authed_page, failures, console)


@allure.feature("AI quality")
@allure.story("AI-CAPTURE-002: генерация слайда фиксируется в логе LLM")
def test_editor_llm_log_captures_slide_generation(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    capture_presentation: int,
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={capture_presentation}",
    )
    before = read_llm_entries(authed_page)

    with capture_ai_network(authed_page) as network:
        _open_editor_ai_menu(authed_page)
        authed_page.locator("#choose_file_type").get_by_text("Слайд", exact=True).click()
        prompt = authed_page.locator("textarea#editContent")
        expect(prompt).to_be_visible(timeout=10_000)
        prompt.fill(SLIDE_PROMPT_MARKER)
        submit = authed_page.locator("#guide-create-presentation-btn")
        expect(submit).to_be_enabled(timeout=10_000)
        with authed_page.expect_response(
            lambda response: response.request.method == "POST"
            and "/ai/" in response.url,
            timeout=180_000,
        ) as response_info:
            submit.click()
        assert response_info.value.status < 400, (
            f"AI-запрос генерации слайда завершился ошибкой "
            f"{response_info.value.status}: {response_info.value.url}"
        )

        fresh = capture_delta(
            before,
            wait_for_llm_entries(authed_page, minimum=len(before) + 1, timeout_s=120),
        )

    llm_entries = [entry for entry in fresh if not entry.get("kind")]
    assert llm_entries, (
        "Генерация слайда не оставила LLM-обменов в логе. "
        f"Состояние лога: {llm_log_status(authed_page)}, виды: "
        f"{[entry.get('kind') for entry in fresh]}"
    )

    errors = [entry for entry in llm_entries if entry_flags(entry)["error"]]
    assert not errors, f"Обмены генерации слайда завершились ошибкой: {errors}"

    answers = [response_text(entry) for entry in llm_entries]
    assert any(answer.strip() for answer in answers), (
        f"Все ответы генерации слайда пустые: {answers}"
    )

    decoded = "\n".join(
        decode_entry_prompt(api_client, auth_token, entry) for entry in llm_entries
    )
    raw = "\n".join(render_messages(entry) for entry in llm_entries)
    assert SLIDE_PROMPT_MARKER in decoded or SLIDE_PROMPT_MARKER in raw, (
        "Промпт слайда не найден в захваченных обменах: "
        f"decoded={decoded[:300]!r}, raw={raw[:300]!r}"
    )

    checks = [
        check.as_dict()
        for check in evaluate_invariants(
            ["non_empty"], "\n".join(answers), thresholds=load_thresholds()
        )
    ]
    assert all(check["ok"] for check in checks), f"Ответ не прошёл инварианты: {checks}"

    summary = summarize_capture(fresh)
    assert summary["errors"] == 0

    artifact = write_capture_artifact(
        fresh,
        network.as_dicts(),
        environment={
            "test_env": TEST_ENV,
            "base_url": BASE_URL,
            "channel": "llm_log+network",
            "scenario": "slide_generation",
        },
        checks=checks,
    )
    document = json.loads(artifact.read_text(encoding="utf-8"))
    allure.attach(
        json.dumps(document["summary"], ensure_ascii=False, indent=2),
        name="ai-capture-slide-summary",
        attachment_type=allure.attachment_type.JSON,
    )

    assert_editor_health(authed_page, failures, console)


@allure.feature("AI quality")
@allure.story("AI-CAPTURE-003: генерация изображения фиксируется в логе LLM")
def test_editor_llm_log_captures_image_generation(
    authed_page: Page,
    ui_base_url: str,
    api_client,
    auth_token,
    capture_presentation: int,
):
    failures, console = open_editor(
        authed_page,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={capture_presentation}",
    )
    before = read_llm_entries(authed_page)

    with capture_ai_network(authed_page) as network:
        click_content_tool(authed_page, "media")
        prompt = authed_page.locator('textarea#editContent[placeholder="Введите запрос..."]')
        expect(prompt).to_be_visible(timeout=10_000)
        prompt.fill(IMAGE_PROMPT_MARKER)

        send_button = authed_page.locator('[class*="search_button"]')
        expect(send_button).to_be_visible(timeout=10_000)
        with authed_page.expect_response(
            lambda response: response.request.method == "POST"
            and (
                "/yandex_art/" in response.url
                or "/ai/" in response.url
                or "/SliderSD/" in response.url
            ),
            timeout=180_000,
        ) as response_info:
            send_button.click()
        assert response_info.value.status < 400, (
            f"AI-запрос генерации изображения завершился ошибкой "
            f"{response_info.value.status}: {response_info.value.url}"
        )

        fresh = _wait_for_kind(authed_page, "imagegen", before, timeout_s=120)

    images = [entry for entry in fresh if entry.get("kind") == "imagegen"]
    assert images, (
        "Генерация изображения не оставила записи imagegen в логе. "
        f"Состояние лога: {llm_log_status(authed_page)}, виды: "
        f"{[entry.get('kind') for entry in fresh]}"
    )

    entry = images[-1]
    body = entry.get("body") or {}
    image_prompt = str(body.get("prompt", "")).strip()
    assert image_prompt, "Генератор изображения получил пустой промпт"
    assert not entry_flags(entry)["error"], (
        f"Генерация изображения завершилась ошибкой: {entry.get('response')}"
    )

    # Editor может подготовить визуальную сцену отдельным LLM-вызовом: тогда
    # исходный запрос пользователя обязан быть виден в захваченных обменах.
    llm_entries = [item for item in fresh if not item.get("kind")]
    raw = "\n".join(render_messages(item) for item in llm_entries)
    decoded = "\n".join(
        decode_entry_prompt(api_client, auth_token, item) for item in llm_entries
    )
    assert IMAGE_PROMPT_MARKER in image_prompt or IMAGE_PROMPT_MARKER in raw or IMAGE_PROMPT_MARKER in decoded, (
        "Запрос пользователя потерялся между UI и генератором изображения: "
        f"image_prompt={image_prompt[:200]!r}, raw={raw[:200]!r}"
    )

    artifact = write_capture_artifact(
        fresh,
        network.as_dicts(),
        environment={
            "test_env": TEST_ENV,
            "base_url": BASE_URL,
            "channel": "llm_log+network",
            "scenario": "image_generation",
        },
        checks=[
            {
                "name": "prompt_passthrough",
                "ok": True,
                "detail": image_prompt[:500],
            }
        ],
    )
    document = json.loads(artifact.read_text(encoding="utf-8"))
    allure.attach(
        json.dumps(document["summary"], ensure_ascii=False, indent=2),
        name="ai-capture-image-summary",
        attachment_type=allure.attachment_type.JSON,
    )

    assert_editor_health(authed_page, failures, console)

