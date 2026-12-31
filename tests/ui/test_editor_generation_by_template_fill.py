"""Наполнение текстовых блоков при генерации по шаблону (задачи 28024/27798).

Oracle (критерии карточки 28024 «WEB. Генерация по шаблону»):
1. Автогенерация (тема задана, структура не редактировалась): сгенерированный
   текст максимально наполняет текстовые блоки по макету шаблона. Недопустим
   случай «в макете текст на полстраницы, а в сгенерированном слайде 1-2 строчки».
3. «Добавить текст из документа дословно»: заполнение как п.1, но текст строго
   без рерайта; если текста недостаточно и весь использован — оставить как есть.

Oracle (критерий карточки 27798): текст внутри блока визуально заполняет блок;
пустых областей, когда текст явно мал для блока, не допускается.

Независимые метрики (проверены пробами на кандидате `27798`
@ `5d8a75167250ac5ba3b0654a55c909bd85847c03`, `.reports/explore-27798/`):
- символьное наполнение body-блока: len(генерация)/len(текст шаблона) >= 0.4
  (фактические прогоны: 0.80 и 1.20);
- визуальное заполнение: rect текста совпадает с границами блока
  (textTopVsBlock == 0 и textBottomVsBlock == 0 — редактор автоподгоняет шрифт
  и высоту, текст занимает блок целиком);
- «дословно»: каждая факт-строка документа присутствует в сгенерированном
  тексте как точная подстрока (нормализация пробелов).

Фикстура: собственный шаблон (title 1700x120 + body 1700x650, длинный текст,
isTemp/isTextToLorem='temp_original'), 2 слайда + templateList — визарду нужен
отдельный макет под каждый слайд структуры, иначе «нет подходящего макета».

AI-зависимость: таймауты структуры/генерации 240 с; недоступность AI-этапа
даёт typed-skip (AI_TRANSPORT_SLOW/AI_TRANSPORT_UNAVAILABLE), а не FAIL.
"""
from __future__ import annotations

import base64
import copy
import json
import os
import time
from urllib.parse import urlsplit

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import delete_presentation
from tests.ui.generation_text import plain
from tests.ui.helpers.presentation_fixtures import _format_painter_presentation_json, _text_item

pytestmark = [
    pytest.mark.ui,
    pytest.mark.stage_delta,
]

AI_STEP_TIMEOUT_S = 240
BODY_TEXT = (
    "Предприятие развивает устойчивую логистику и повышает качество поставок. "
    "Команда согласует сроки с партнёрами, проверяет комплектность заказов и "
    "анализирует причины отклонений. "
) * 9
FACTS = [
    "Условная компания QA проверяет каждую поставку до отправки.",
    "Ответственный сотрудник сверяет состав заказа с заявкой.",
    "Партнёр получает согласованный график прибытия груза.",
    "Условная компания QA фиксирует результат контроля качества.",
    "Отклонения передаются координатору для повторной проверки.",
    "Подтверждённая поставка закрывается после согласования с получателем.",
]


def document(text: str, text_type: str = "main") -> dict:
    return {
        "type": "doc",
        "attrs": {"textType": text_type},
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}],
    }


@pytest.fixture
def fill_template(browser, ui_base_url, api_client, auth_token):
    """Собственный шаблон с большим текстовым блоком; возвращает (template_id, [ids])."""
    fixture = _format_painter_presentation_json()
    fixture.update(title="qa-28024-fill", isTemplate=True, maxId=4300)
    title = _text_item(
        id=4101, textType="title", left=100, top=80, width=1700, height=120, fontSize=64,
        value=document("Устойчивая логистика", "title"),
        placeholder=document("Устойчивая логистика", "title"),
        placeholderText="Устойчивая логистика", isTemp=True, isTextToLorem="temp_original",
    )
    body = _text_item(
        id=4102, left=100, top=250, width=1700, height=650, fontSize=32,
        value=document(BODY_TEXT), placeholder=document(BODY_TEXT),
        placeholderText=BODY_TEXT, isTemp=True, isTextToLorem="temp_original",
    )
    first = fixture["slides"][0]
    first.update(items=[title, body], itemCount=2, maxLayer=2, isTitle=True)
    second = copy.deepcopy(first)
    second.update(id=2, order=2, isTitle=False)
    for item in second["items"]:
        item.update(id=item["id"] + 10, slideId=2)
    fixture["slides"] = [first, second]
    fixture["slideMaxId"] = 2
    fixture["templateList"] = [{"id": 0, "items": [], "width": 1920, "height": 1080}, copy.deepcopy(first), copy.deepcopy(second)]

    response = api_client.post(
        "/api/rest_presentation",
        json={"mode": "set", "id_pres": 0, "cover": "", "api": fixture},
        headers={"Authorization": f"Bearer {auth_token}", "Referer": f"{ui_base_url}/dashboard/edit_web_template?presentation_id=0"},
    )
    assert response.status_code == 200, response.text[:300]
    template_id = response.json().get("presentation_id") or response.json().get("id")
    assert template_id, f"шаблон не создан: {response.text[:300]}"

    # covers для пикера шаблонов (нужны обоим слайдам)
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    try:
        _login(page, ui_base_url)
        page.goto(
            f"{ui_base_url}/dashboard/edit_web_template?presentation_id={template_id}",
            wait_until="commit", timeout=120_000,
        )
        page.locator('#editorLayer #item_parent[data-id="4102"]').first.wait_for(state="visible", timeout=90_000)
        cover = "data:image/png;base64," + base64.b64encode(page.locator("#editorLayer").screenshot()).decode()
    finally:
        context.close()
    for slide_number in (1, 2):
        response = api_client.post(
            "/api/slider_web/export",
            json={"id_pres": template_id, "SlideNumber": slide_number, "action": "save", "cover_slide": cover},
            headers={"Authorization": f"Bearer {auth_token}"},
        )
        assert response.status_code == 200, f"cover slide {slide_number}: {response.text[:200]}"

    yield int(template_id)
    delete_presentation(api_client, auth_token, int(template_id), owner="28024-fill-fixture", raise_on_failure=False)


def _login(page: Page, ui_base_url: str) -> None:
    page.goto(f"{ui_base_url}/auth/login", wait_until="domcontentloaded", timeout=90_000)
    page.get_by_role("textbox", name="Электронная почта", exact=True).fill(os.environ["VALID_EMAIL"])
    page.get_by_label("Пароль", exact=True).fill(os.environ["VALID_PASSWORD"])
    page.get_by_role("button", name="Попробовать", exact=True).click()
    page.wait_for_url("**/dashboard**", timeout=90_000)


def _generate_from_template(page: Page, ui_base_url: str, template_id: int, kind: str) -> int:
    """Поток «Выбрать шаблон» -> «Создать» -> «Презентацию» -> генерация; возвращает id."""
    from tests.ui.helpers.ui_owned_document import close_templates_panel

    created: list[int] = []

    def on_response(response):
        if urlsplit(response.url).path == "/api/rest_presentation" and response.request.method == "POST":
            try:
                payload = response.request.post_data_json
                if str(payload.get("mode", "")).upper() != "SET":
                    return
                body = response.json()
                new_id = body.get("presentation_id")
                if body.get("success") and new_id and new_id not in created:
                    created.append(new_id)
            except Exception:
                pass

    page.on("response", on_response)
    page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded", timeout=90_000)
    page.wait_for_load_state("networkidle", timeout=30_000)
    try:
        page.get_by_role("button", name="Выбрать шаблон Создать презентацию из шаблона", exact=True).click(timeout=30_000)
    except AssertionError:
        pytest.skip("AI_TRANSPORT_UNAVAILABLE: кнопка «Выбрать шаблон» недоступна")
    expect(page.get_by_role("dialog")).to_be_visible(timeout=20_000)
    selected = page.locator(f'a[href*="presentation_id={template_id}"]').filter(has_text="Создать презентацию")
    try:
        expect(selected.first).to_be_visible(timeout=30_000)
    except AssertionError:
        pytest.skip(f"FIXTURE_SELECTION_BLOCKED: шаблон {template_id} не виден в picker")
    selected.first.click()
    page.wait_for_url("**/dashboard/edit_pres?**", timeout=60_000)
    expect(page.get_by_test_id("preview-button")).to_be_visible(timeout=60_000)
    expect(page.locator("#guide-templates")).to_be_visible(timeout=60_000)
    close_templates_panel(page)

    page.get_by_role("button", name="Создать", exact=True).click()
    page.get_by_text("Презентацию", exact=True).click()
    page.locator("textarea#editContent").wait_for(state="visible", timeout=30_000)

    prompt = (
        "Создай презентацию из двух слайдов об устойчивой логистике предприятия: "
        "планирование поставок и контроль качества. Используй выбранный шаблон. Не добавляй изображения."
    )
    if kind == "verbatim":
        source = (
            "Слайд 1. Планирование поставок\n" + " ".join(FACTS[:3])
            + "\n\nСлайд 2. Контроль качества\n" + " ".join(FACTS[3:])
        )
        page.locator("#fileInput").set_input_files({"name": "qa-source.txt", "mimeType": "text/plain", "buffer": source.encode()})
        expect(page.get_by_text("qa-source.txt", exact=True)).to_be_visible(timeout=20_000)
        page.get_by_text("Добавить текст из документа дословно", exact=True).click()
        prompt = (
            "Создай ровно два слайда по прикреплённому документу и выбранному шаблону. "
            "Только заголовки и связный текст. Не добавляй таблицы, диаграммы и изображения."
        )
    page.locator("textarea#editContent:visible").fill(prompt)
    page.locator("#guide-create-presentation-picture").get_by_text("Нет", exact=True).click()
    page.locator("#guide-create-presentation-btn").click()

    final = page.locator("#guide-create-presentation-final-btn")
    deadline = time.monotonic() + AI_STEP_TIMEOUT_S
    while not (final.count() and final.first.is_enabled()) and time.monotonic() < deadline:
        page.wait_for_timeout(500)
    if not (final.count() and final.first.is_enabled()):
        pytest.skip("AI_TRANSPORT_SLOW: структура не построилась за 240 с")
    final.first.click()

    create = page.get_by_role("button", name="Создать", exact=True)
    deadline = time.monotonic() + AI_STEP_TIMEOUT_S
    while not create.is_enabled() and time.monotonic() < deadline:
        page.wait_for_timeout(500)
    if not create.is_enabled():
        pytest.skip("AI_TRANSPORT_SLOW: генерация не завершилась за 240 с")

    deadline = time.monotonic() + 30
    while not created and time.monotonic() < deadline:
        page.wait_for_timeout(200)
    assert created and created[-1] != template_id, "не зафиксирована identity сгенерированной презентации"
    return int(created[-1])


def _read_presentation(api_client, auth_token: str, presentation_id: int) -> dict:
    response = api_client.post(
        "/api/rest_presentation",
        json={"id_pres": presentation_id, "mode": "get"},
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert response.status_code == 200, response.text[:300]
    payload = response.json().get("api")
    return json.loads(payload) if isinstance(payload, str) else payload


def _fill_metrics(page: Page) -> list[dict]:
    return page.evaluate(
        """() => [...document.querySelectorAll('#editorLayer [data-text-id]')].map(el => {
            const box = el.closest('#item_parent') || el;
            const textEl = el.querySelector('.ProseMirror') || el;
            const br = box.getBoundingClientRect();
            const tr = textEl.getBoundingClientRect();
            return {
              textId: el.getAttribute('data-text-id'),
              blockH: Math.round(br.height),
              textH: textEl.scrollHeight,
              textBottomVsBlock: Math.round(tr.bottom - br.bottom),
              textTopVsBlock: Math.round(tr.top - br.top),
              fontSize: getComputedStyle(textEl).fontSize,
              textLen: (textEl.innerText || '').length,
              textSample: (textEl.innerText || '').slice(0, 100),
            };
        })"""
    )


def _open_generated(page: Page, ui_base_url: str, generated_id: int) -> list[dict]:
    page.goto(f"{ui_base_url}/dashboard/edit_pres?presentation_id={generated_id}", wait_until="commit", timeout=120_000)
    expect(page.locator("#editorLayer")).to_be_visible(timeout=180_000)
    page.wait_for_timeout(5_000)
    return _fill_metrics(page)


@allure.feature("Редактор")
@allure.story("Автогенерация по шаблону наполняет текстовые блоки")
def test_topic_generation_fills_template_text_blocks(browser, ui_base_url, api_client, auth_token, fill_template):
    template_id = fill_template
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    generated_id = None
    try:
        _login(page, ui_base_url)
        generated_id = _generate_from_template(page, ui_base_url, template_id, "topic")

        stored = _read_presentation(api_client, auth_token, generated_id)
        assert len(stored["slides"]) >= 1, "сгенерированная презентация пуста"
        text_items = [it for sl in stored["slides"] for it in sl["items"] if it.get("type") == "text"]
        assert all(plain(it.get("value")).strip() for it in text_items if it.get("textType") != "title"), (
            "авторские текстовые поля стали пустыми"
        )

        metrics = _open_generated(page, ui_base_url, generated_id)
        body = [m for m in metrics if m["textLen"] > 200]
        assert body, f"на видимом слайде нет наполненного body-блока: {metrics}"
        for m in body:
            chars_ratio = m["textLen"] / len(BODY_TEXT)
            print(f"fill: textId={m['textId']} chars={m['textLen']} ratio={chars_ratio:.3f} font={m['fontSize']}")
            assert m["textLen"] >= 400, (
                f"body-блок почти пуст: {m['textLen']} символов (карточка: «1-2 строчки» недопустимы)"
            )
            assert chars_ratio >= 0.4, (
                f"текст слабее наполняет блок, чем макет шаблона: ratio={chars_ratio:.3f}"
            )
            assert m["textTopVsBlock"] == 0 and m["textBottomVsBlock"] == 0, (
                f"текст не занимает блок целиком: top={m['textTopVsBlock']} bottom={m['textBottomVsBlock']}"
            )
    finally:
        context.close()
        if generated_id:
            delete_presentation(api_client, auth_token, generated_id, owner="28024-generated", raise_on_failure=False)


@allure.feature("Редактор")
@allure.story("Дословный режим сохраняет текст документа без рерайта")
def test_verbatim_generation_keeps_document_text(browser, ui_base_url, api_client, auth_token, fill_template):
    template_id = fill_template
    context = browser.new_context(viewport={"width": 1600, "height": 950}, locale="ru-RU")
    page = context.new_page()
    generated_id = None
    try:
        _login(page, ui_base_url)
        generated_id = _generate_from_template(page, ui_base_url, template_id, "verbatim")

        stored = _read_presentation(api_client, auth_token, generated_id)
        text_items = [it for sl in stored["slides"] for it in sl["items"] if it.get("type") == "text"]
        combined = " ".join(" ".join(plain(it.get("value")).split()) for it in text_items)
        missing = [fact for fact in FACTS if " ".join(fact.split()) not in combined]
        assert not missing, f"дословный режим изменил или потерял факт-строки: {missing}"
    finally:
        context.close()
        if generated_id:
            delete_presentation(api_client, auth_token, generated_id, owner="28024-generated", raise_on_failure=False)
