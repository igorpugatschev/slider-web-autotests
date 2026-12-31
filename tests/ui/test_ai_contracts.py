"""AI UI contract coverage for Dashboard and Editor.

These tests implement the stable UI-contract part of docs/ui/AI_Test_Cases.md.
Transport smoke with real AI requests lives in test_editor_dashboard_ai_layer.py;
semantic quality evaluation remains a separate AI-quality layer.
"""

import json
import re
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    click_content_tool,
    open_editor,
)


AI_ACCEPT_CONTRACT = ".txt,.docx,.pptx,.xlsx,.pdf"
AI_CREATE_ROUTES = ("/dashboard/create_ai", "/create_ai")
FIGMA_EDITOR_DEV_COPY_NODE = (
    "Figma: Slider Editor Dev Copy / Editor design / node 27:21"
)
AI_ROUTE_PARTS = (
    # services/gigachat/gigachat.js использует /ai/v1/llm как канонический путь.
    "/ai/v1/llm",
    "/ai/v3/gigachat",
    "/ai/v4/gigachat",
    "/api-llm/v1/chat/completions",
    "/api/v1/gigachat/files",
    "/api/v1/yandex_art/generate",
    "/api/v2/yandex_art/generate",
    "/api/slider_ai",
)
ATTACHMENT_FIXTURE_NAME = "figma-state-one-file.txt"


def _watch_page(page: Page) -> tuple[list[str], list[str], list[str]]:
    failures: list[str] = []
    console: list[str] = []
    ai_requests: list[str] = []

    page.on(
        "response",
        lambda response: failures.append(f"{response.status} {response.url}")
        if response.status >= 500
        else None,
    )
    page.on("console", lambda message: console.append(message.text) if message.type == "error" else None)
    page.on(
        "request",
        lambda request: ai_requests.append(f"{request.method} {request.url}")
        if any(part in request.url for part in AI_ROUTE_PARTS)
        else None,
    )
    return failures, console, ai_requests


def _assert_page_health(page: Page, failures: list[str], console: list[str]) -> None:
    body_text = page.locator("body").inner_text(timeout=10_000).strip()
    assert body_text, "Страница стала пустой"
    assert not failures, f"5xx во время AI contract-проверки: {failures}"
    assert not console, f"console.error во время AI contract-проверки: {console}"


def _open_dashboard_create_ai(page: Page, ui_base_url: str) -> tuple[list[str], list[str], list[str]]:
    failures, console, ai_requests = _watch_page(page)
    response = page.goto(f"{ui_base_url}/dashboard/create_ai", wait_until="domcontentloaded")
    assert response is not None and response.status == 200
    expect(page.locator("textarea#editContent")).to_be_visible(timeout=20_000)
    return failures, console, ai_requests


def _assert_create_ai_form_contract(page: Page, expected_placeholder: str, submit_text: str) -> None:
    prompt = page.locator("textarea#editContent")
    expect(prompt).to_be_visible(timeout=10_000)
    assert prompt.get_attribute("placeholder") == expected_placeholder

    file_input = page.locator('input#fileInput[type="file"]')
    expect(file_input).to_be_attached(timeout=10_000)
    assert file_input.get_attribute("accept") == AI_ACCEPT_CONTRACT

    submit = page.locator("#guide-create-presentation-btn")
    expect(submit).to_be_visible(timeout=10_000)
    expect(submit).to_contain_text(submit_text, timeout=10_000)
    expect(submit).to_be_disabled(timeout=10_000)


def _assert_image_source_choices(page: Page) -> None:
    image_container = page.locator("#guide-create-presentation-picture")
    expect(image_container).to_be_visible(timeout=10_000)
    # FormPictures.tsx рендерит внутреннюю опцию 'Ai' подписью 'ИИ'.
    for label in ("ИИ", "Библиотека", "Нет"):
        expect(image_container.get_by_text(label, exact=True)).to_be_visible(timeout=10_000)


def _write_ai_attachment(tmp_path: Path) -> Path:
    attachment = tmp_path / ATTACHMENT_FIXTURE_NAME
    attachment.write_text("Figma one-file attachment state for Slider AI UI contract.\n")
    return attachment


def _attach_file_to_ai_form(page: Page, attachment: Path) -> None:
    file_input = page.locator('input#fileInput[type="file"]')
    expect(file_input).to_be_attached(timeout=10_000)
    file_input.set_input_files(str(attachment))
    expect(page.get_by_text(attachment.name, exact=True)).to_be_visible(timeout=10_000)


def _assert_no_ai_requests(ai_requests: list[str], action: str) -> None:
    assert not ai_requests, f"{action} не должен отправлять AI-запросы: {ai_requests}"


def _open_ai_editor(page: Page, ui_base_url: str, presentation_id: int):
    return open_editor(page, f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}")


def _open_editor_ai_menu(page: Page) -> None:
    ai_button = page.locator('button#guide-create-presentation[data-modal-type="ai"]')
    expect(ai_button).to_be_visible(timeout=10_000)
    ai_button.click()
    expect(page.locator("#choose_file_type")).to_be_visible(timeout=10_000)


def _click_ai_menu_item(page: Page, label: str) -> None:
    item = page.locator("#choose_file_type").get_by_text(label, exact=True)
    expect(item).to_be_visible(timeout=10_000)
    item.click()


@allure.feature("Dashboard AI contract")
@allure.story("AI-DASH-CONTRACT-003/004: direct create_ai route exposes form contract")
@pytest.mark.ai
def test_dashboard_create_ai_direct_route_form_contract(authed_page: Page, ui_base_url):
    failures, console, ai_requests = _open_dashboard_create_ai(authed_page, ui_base_url)

    assert any(route in authed_page.url for route in AI_CREATE_ROUTES)
    _assert_create_ai_form_contract(
        authed_page,
        "Опишите задачу для создания презентации или перетащите файлы...",
        "Создать структуру",
    )
    _assert_image_source_choices(authed_page)
    # Тумблера «Не генерировать титульный слайд» в UI нет: решение об обложке
    # принимает модель (28254), поэтому контракт формы его не проверяет.
    assert not ai_requests, f"Открытие формы не должно отправлять AI-запросы: {ai_requests}"
    _assert_page_health(authed_page, failures, console)


@allure.feature("Dashboard AI contract")
@allure.story("AI-DASH-BOUNDARY-001: minimal valid prompt enables create structure")
@pytest.mark.ai
def test_dashboard_create_ai_minimal_prompt_enables_submit_without_request(authed_page: Page, ui_base_url):
    failures, console, ai_requests = _open_dashboard_create_ai(authed_page, ui_base_url)

    authed_page.locator("textarea#editContent").fill("Сделай презентацию о QA")
    expect(authed_page.locator("#guide-create-presentation-btn")).to_be_enabled(timeout=10_000)
    assert not ai_requests, f"Заполнение prompt не должно отправлять AI-запросы: {ai_requests}"
    _assert_page_health(authed_page, failures, console)


@allure.feature("Dashboard AI contract")
@allure.story("AI-DASH-FIGMA-001: create_ai supports one attached file state from Figma")
@pytest.mark.ai
def test_dashboard_create_ai_one_file_attachment_state_contract(
    authed_page: Page, ui_base_url, tmp_path
):
    """Covers Figma state: "Генерация слайдов / прикреплен 1 файл".

    The contract intentionally stops before submit: attaching a file and filling
    the prompt must not auto-send AI traffic.
    """
    allure.dynamic.description(FIGMA_EDITOR_DEV_COPY_NODE)
    failures, console, ai_requests = _open_dashboard_create_ai(authed_page, ui_base_url)
    attachment = _write_ai_attachment(tmp_path)

    authed_page.locator("textarea#editContent").fill("Сделай презентацию по приложенному файлу")
    _attach_file_to_ai_form(authed_page, attachment)

    expect(authed_page.locator("#guide-create-presentation-btn")).to_be_enabled(timeout=10_000)
    _assert_no_ai_requests(ai_requests, "Заполнение prompt и прикрепление файла")
    _assert_page_health(authed_page, failures, console)


@allure.feature("Dashboard AI contract")
@allure.story("AI-DASH-CONTRACT-002: dashboard AI card opens create_ai iframe")
@pytest.mark.ai
def test_dashboard_ai_card_opens_create_ai_iframe(authed_page: Page, ui_base_url):
    failures, console, ai_requests = _watch_page(authed_page)
    response = authed_page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded")
    assert response is not None and response.status == 200
    authed_page.wait_for_load_state("networkidle", timeout=20_000)
    expect(authed_page.get_by_role("heading", name="Презентации").first).to_be_visible(timeout=20_000)

    create_ai_card = authed_page.get_by_role(
        "button",
        name="Создать с ИИ Создать презентацию с помощью ИИ",
        exact=True,
    )
    expect(create_ai_card).to_be_visible(timeout=10_000)
    create_ai_card.click()

    iframe = authed_page.locator('iframe[src*="/dashboard/create_ai"]')
    expect(iframe).to_be_attached(timeout=10_000)
    assert "/dashboard/create_ai" in (iframe.get_attribute("src") or "")
    assert not ai_requests, f"Открытие iframe не должно отправлять AI-запросы: {ai_requests}"
    _assert_page_health(authed_page, failures, console)


@allure.feature("Editor AI contract")
@allure.story("AI-EDIT-CONTRACT-001: main AI menu exposes presentation, slide and translation actions")
@pytest.mark.ai
def test_editor_ai_menu_contract(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)

    _open_editor_ai_menu(authed_page)
    menu = authed_page.locator("#choose_file_type")
    for label in ("Презентацию", "Слайд", "Перевод"):
        expect(menu.get_by_text(label, exact=True)).to_be_visible(timeout=10_000)

    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor AI contract")
@allure.story("AI-EDIT-PRES-CONTRACT-001: create presentation modal exposes prompt/upload contract")
@pytest.mark.ai
def test_editor_create_presentation_modal_contract(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)

    _open_editor_ai_menu(authed_page)
    _click_ai_menu_item(authed_page, "Презентацию")
    expect(authed_page.get_by_text("Создать презентацию", exact=True)).to_be_visible(timeout=10_000)
    _assert_create_ai_form_contract(
        authed_page,
        "Опишите задачу для создания презентации или перетащите файлы...",
        "Создать структуру",
    )
    _assert_image_source_choices(authed_page)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor AI contract")
@allure.story("AI-EDIT-SLIDE-CONTRACT-001: create slide modal exposes prompt/upload contract")
@pytest.mark.ai
def test_editor_create_slide_modal_contract(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)

    _open_editor_ai_menu(authed_page)
    _click_ai_menu_item(authed_page, "Слайд")
    expect(authed_page.locator('[class*="headerTitle"]').filter(has_text="Создать слайд")).to_be_visible(
        timeout=10_000
    )
    _assert_create_ai_form_contract(
        authed_page,
        "Опишите задачу для создания слайда или перетащите файлы...",
        "Создать слайд",
    )
    _assert_image_source_choices(authed_page)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor AI contract")
@allure.story("AI-EDIT-SLIDE-FIGMA-001: create slide modal supports one attached file state")
@pytest.mark.ai
def test_editor_create_slide_modal_one_file_attachment_state_contract(
    authed_page: Page, ui_base_url, ui_presentation_id, tmp_path
):
    """Covers Figma state: "Генерация слайдов / прикреплен 1 файл"."""
    allure.dynamic.description(FIGMA_EDITOR_DEV_COPY_NODE)
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)
    _, _, ai_requests = _watch_page(authed_page)
    attachment = _write_ai_attachment(tmp_path)

    _open_editor_ai_menu(authed_page)
    _click_ai_menu_item(authed_page, "Слайд")
    prompt = authed_page.locator("textarea#editContent")
    prompt.fill("Добавь один слайд по приложенному файлу")
    _attach_file_to_ai_form(authed_page, attachment)

    expect(authed_page.locator("#guide-create-presentation-btn")).to_be_enabled(timeout=10_000)
    _assert_no_ai_requests(ai_requests, "Заполнение prompt и прикрепление файла в editor modal")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor AI contract")
@allure.story("AI-EDIT-TEXT-CONTRACT-001: text AI panel exposes prompt and send action")
@pytest.mark.ai
def test_editor_text_ai_panel_contract(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)

    click_content_tool(authed_page, "text")
    expect(authed_page.get_by_text("Генерация Slider Ai", exact=True)).to_be_visible(timeout=10_000)
    expect(authed_page.get_by_text("Введите запрос для генерации текста", exact=True)).to_be_visible(timeout=10_000)
    prompt = authed_page.locator('textarea#editContent[placeholder="Введите запрос..."]')
    expect(prompt).to_be_visible(timeout=10_000)
    expect(authed_page.locator('[class*="search_button"]').first).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor AI contract")
@allure.story("AI-EDIT-IMG-CONTRACT-001: image AI panel exposes prompt and send action")
@pytest.mark.ai
def test_editor_image_ai_panel_contract(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)

    click_content_tool(authed_page, "media")
    expect(authed_page.get_by_text("Генерация Slider Ai", exact=True)).to_be_visible(timeout=10_000)
    expect(authed_page.get_by_text("Введите запрос для генерации картинки", exact=True)).to_be_visible(timeout=10_000)
    prompt = authed_page.locator('textarea#editContent[placeholder="Введите запрос..."]')
    expect(prompt).to_be_visible(timeout=10_000)
    expect(authed_page.locator('[class*="search_button"]').first).to_be_visible(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor AI contract")
@allure.story("AI-EDIT-PROMPT-FIGMA-001: filled text/image prompts do not auto-send")
@pytest.mark.ai
@pytest.mark.parametrize(
    ("modal_type", "prompt_text"),
    [
        ("text", "Перепиши выделенный текст короче"),
        ("media", "Создай изображение для слайда о качестве"),
    ],
)
def test_editor_ai_prompt_filled_state_does_not_autosend(
    authed_page: Page, ui_base_url, ui_presentation_id, modal_type, prompt_text
):
    """Covers Figma states: text/image generation input filled."""
    allure.dynamic.description(FIGMA_EDITOR_DEV_COPY_NODE)
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)
    _, _, ai_requests = _watch_page(authed_page)

    click_content_tool(authed_page, modal_type)
    prompt = authed_page.locator('textarea#editContent[placeholder="Введите запрос..."]')
    expect(prompt).to_be_visible(timeout=10_000)
    prompt.fill(prompt_text)

    assert prompt.input_value() == prompt_text
    expect(authed_page.locator('[class*="search_button"]').first).to_be_visible(timeout=10_000)
    _assert_no_ai_requests(ai_requests, "Заполнение AI prompt")
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor AI contract")
@allure.story("AI-EDIT-TR-CONTRACT-001/002: translation modal exposes scopes and language list")
@pytest.mark.ai
def test_editor_translation_modal_contract(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)

    _open_editor_ai_menu(authed_page)
    _click_ai_menu_item(authed_page, "Перевод")
    expect(authed_page.locator('[class*="headerTitle"]').filter(has_text="Перевод")).to_be_visible(
        timeout=10_000
    )
    expect(authed_page.get_by_text("Что перевести?", exact=True)).to_be_visible(timeout=10_000)
    for scope in ("Текущий слайд", "Всю презентацию"):
        expect(authed_page.get_by_text(scope, exact=True)).to_be_visible(timeout=10_000)

    search = authed_page.locator('input[placeholder="Начните вводить"]')
    expect(search).to_be_visible(timeout=10_000)
    for language in ("Английский", "Русский", "Китайский", "Японский", "Французский"):
        expect(authed_page.get_by_text(language, exact=True)).to_be_visible(timeout=10_000)

    translate_button = authed_page.get_by_role("button", name=re.compile(r"^Перевести$"))
    expect(translate_button).to_be_visible(timeout=10_000)
    expect(translate_button).to_be_disabled(timeout=10_000)
    assert_editor_health(authed_page, failures, console)


@allure.feature("Editor AI contract")
@allure.story("AI-EDIT-TR-FIGMA-001: language search and scope switch keep translation idle")
@pytest.mark.ai
def test_editor_translation_language_search_and_scope_switch_contract(
    authed_page: Page, ui_base_url, ui_presentation_id
):
    """Covers Figma states: language list, search input, selected scope panel."""
    allure.dynamic.description(FIGMA_EDITOR_DEV_COPY_NODE)
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)
    _, _, ai_requests = _watch_page(authed_page)

    _open_editor_ai_menu(authed_page)
    _click_ai_menu_item(authed_page, "Перевод")
    search = authed_page.locator('input[placeholder="Начните вводить"]')
    expect(search).to_be_visible(timeout=10_000)
    search.fill("анг")
    expect(authed_page.get_by_text("Английский", exact=True)).to_be_visible(timeout=10_000)

    authed_page.get_by_text("Всю презентацию", exact=True).click()
    translate_button = authed_page.get_by_role("button", name=re.compile(r"^Перевести$"))
    expect(translate_button).to_be_visible(timeout=10_000)
    _assert_no_ai_requests(ai_requests, "Поиск языка и переключение scope")
    assert_editor_health(authed_page, failures, console)


# Ответ бэкенда из карточки 28614: модель отклонила сам промпт (invalid_request_error).
PROMPT_REJECTION_BODY = {
    "success": False,
    "amount_in_queue": 59,
    "data": {
        "message": {
            "error": {
                "message": "Я не могу сгенерировать это изображение. Давайте попробуем другую тему.",
                "type": "invalid_request_error",
            }
        }
    },
}
PROMPT_REJECTION_TEXT = "Произошла ошибка генерации. Пожалуйста, измените промпт"


@allure.feature("Editor AI contract")
@allure.story(
    "Отклонение промпта показывает окно ошибки и блокирует отправку до правки промпта"
)
@pytest.mark.ai
def test_editor_image_ai_prompt_rejection_locks_submit(
    authed_page: Page, ui_base_url, ui_presentation_id
):
    failures, console = _open_ai_editor(authed_page, ui_base_url, ui_presentation_id)

    # Подменяем ответ генерации на реальный ответ из задачи: сеть не вызывается.
    authed_page.route(
        re.compile(r".*/api/v[12]/yandex_art/generate.*"),
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(PROMPT_REJECTION_BODY),
        ),
    )

    click_content_tool(authed_page, "media")
    expect(authed_page.get_by_text("Генерация Slider Ai", exact=True)).to_be_visible(timeout=10_000)
    prompt = authed_page.locator('textarea#editContent[placeholder="Введите запрос..."]')
    # div[class*=search_button] оборачивает настоящий button (SliderButton),
    # поэтому состояние disabled проверяется на кнопке внутри обёртки.
    submit = authed_page.locator('[class*="search_button"] button').first
    expect(prompt).to_be_visible(timeout=10_000)
    expect(submit).to_be_visible(timeout=10_000)

    prompt.fill("запрещённый для генерации промпт")
    expect(submit).to_be_enabled()
    submit.click()

    message = authed_page.get_by_text(PROMPT_REJECTION_TEXT, exact=True)
    expect(message).to_be_visible(timeout=15_000)
    expect(submit).to_be_disabled()

    # Значения из макета 14512-98114 (ledger .reports/figma/28614/mockup-properties.json):
    # текст ошибки Manrope 12/400, заливка #1A1A1B с opacity 0.6, lineHeight 14.4.
    measured = message.evaluate(
        """el => {
            // Берём самый вложенный элемент с этим текстом: паддинги и размер
            // наследуются, поэтому измерять нужно носитель текста.
            let node = el;
            for (const child of el.querySelectorAll('*')) {
              if ((child.textContent || '').trim() === el.textContent.trim()) node = child;
            }
            const s = getComputedStyle(node);
            return {fontSize: s.fontSize, fontWeight: s.fontWeight,
                    color: s.color, fontFamily: s.fontFamily};
        }"""
    )
    assert measured["fontSize"] == "12px", f"font-size не по макету: {measured}"
    assert measured["fontWeight"] == "400", f"font-weight не по макету: {measured}"
    # В макете заливка #1A1A1B задана с opacity 0.6, браузер отдаёт её как rgba.
    assert measured["color"] in {"rgb(26, 26, 27)", "rgba(26, 26, 27, 0.6)"}, (
        f"цвет не по макету: {measured}"
    )
    assert "Manrope" in measured["fontFamily"], f"шрифт не по макету: {measured}"

    # Правка промпта разблокирует отправку.
    prompt.fill("запрещённый для генерации промпт 2")
    expect(submit).to_be_enabled()

    assert_editor_health(authed_page, failures, console)
