"""Область видимости исходных слайдов при генерации одного слайда (задача 27586).

Пользовательский сценарий: в Редакторе «Создать» → «Слайд», прикрепить
PPTX-презентацию и попросить создать слайд на основе конкретного слайда
источника. Ожидание продукта: в запрос генерации уходит содержимое только
выбранного исходного слайда, остальные слайды презентации не участвуют.

Oracle построен на уровне тела запроса к /ai/v1/llm: запрос фиксируется
дословно, поэтому проверка не зависит от того, как модель переформулирует
ответ. Дополнительно проверяется, что бинарный PPTX не уходит в модель
(иначе через файловый путь GigaChat вернулись бы все слайды источника).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Page, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
)

pytestmark = [
    pytest.mark.ui,
    pytest.mark.stage_delta,
    pytest.mark.ai,
    pytest.mark.ai_transport,
]


@pytest.fixture()
def ui_presentation_id(api_client, auth_token) -> int:
    """Собственная презентация на сценарий.

    env `UI_PRESENTATION_ID` указывает на шаблон «Стандартный шаблон», писать в
    который нельзя: генерация молча не стартует. Сценарий создаёт одноразовую
    презентацию и удаляет её после проверки.
    """
    presentation_id = create_disposable_presentation(api_client, auth_token)
    yield presentation_id
    delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)

FIXTURE = (
    Path(__file__).resolve().parents[2] / "data" / "pptx" / "source_slide_scope_fixture.pptx"
)
TARGET_BODY_MARKER = "МАРКЕР-СЛАЙДА-ТРИ"
TARGET_TABLE_MARKER = "ТАБЛИЦА-СЛАЙДА-ТРИ"
FOREIGN_MARKERS = {
    "слайд 1": "МАРКЕР-СЛАЙДА-ОДИН",
    "слайд 2": "МАРКЕР-СЛАЙДА-ДВА",
    "слайд 4": "МАРКЕР-СЛАЙДА-ЧЕТЫРЕ",
}
FOREIGN_TITLES = ("Источник один", "Источник два", "Источник четыре")
ALL_BODY_MARKERS = tuple(FOREIGN_MARKERS.values()) + (TARGET_BODY_MARKER,)
SCOPE_REQUEST_MARKER = "select_source_slides"
ZIP_SIGNATURE = "PK\x03\x04"
SCOPE_ERROR_TEXTS = (
    "Не удалось определить исходные слайды",
    "Границы исходных слайдов презентации не сохранены",
)
LLM_ROUTE_PARTS = ("/ai/v1/llm", "/ai/v3/gigachat", "/api-llm/v1/chat/completions")


def _capture_llm_bodies(page: Page) -> list[str]:
    """Собирает тела POST-запросов к LLM-маршрутам."""
    bodies: list[str] = []

    def on_request(request) -> None:
        if request.method != "POST":
            return
        if not any(part in request.url for part in LLM_ROUTE_PARTS):
            return
        data = request.post_data
        if not data:
            # FormData и потоковые тела отдают содержимое только через буфер.
            buffer = request.post_data_buffer
            data = buffer.decode("utf-8", "ignore") if buffer else None
        if data:
            bodies.append(data)
            target = os.getenv("QA_LLM_BODY_DIR")
            if target:
                Path(target).mkdir(parents=True, exist_ok=True)
                (Path(target) / f"body-{len(bodies):02d}.txt").write_text(
                    f"{request.url}\n\n{data}", encoding="utf-8"
                )

    page.on("request", on_request)
    return bodies


def _wait_for_body(
    page: Page, bodies: list[str], marker: str, timeout_s: int | None = None
) -> str:
    """Ждёт тело запроса к модели.

    Ожидание идёт через page.wait_for_timeout: синхронный API Playwright
    доставляет события request только пока клиент обслуживает соединение,
    поэтому блокирующий time.sleep здесь скрывал бы уже ушедшие запросы.
    """
    timeout_s = timeout_s or int(os.getenv("QA_LLM_WAIT_S", "900"))
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        for body in bodies:
            if marker in body:
                return body
        page.wait_for_timeout(500)
    raise AssertionError(
        f"За {timeout_s} с не появился запрос к модели с маркером {marker!r}. "
        f"Всего запросов к LLM: {len(bodies)}"
    )


def _wait_for_alert_text(page: Page, expected_texts: tuple[str, ...], timeout_s: int = 90) -> list[str]:
    """Ждёт появления alert с одним из ожидаемых текстов и возвращает все тексты."""
    deadline = time.monotonic() + timeout_s
    texts: list[str] = []
    while time.monotonic() < deadline:
        alerts = page.get_by_role("alert")
        texts = [
            alerts.nth(index).inner_text()
            for index in range(alerts.count())
            if alerts.nth(index).is_visible()
        ]
        if any(expected in text for text in texts for expected in expected_texts):
            return texts
        time.sleep(0.5)
    return texts


def _open_create_slide_modal(page: Page, ui_base_url: str, presentation_id: int) -> None:
    editor_url = f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}"
    try:
        page.goto(editor_url, wait_until="domcontentloaded", timeout=90_000)
    except PlaywrightTimeoutError:
        page.goto(editor_url, wait_until="domcontentloaded", timeout=90_000)
    ai_button = page.locator('button#guide-create-presentation[data-modal-type="ai"]')
    expect(ai_button).to_be_visible(timeout=30_000)
    ai_button.click()
    menu = page.locator("#choose_file_type")
    expect(menu).to_be_visible(timeout=15_000)
    menu.get_by_text("Слайд", exact=True).click()
    expect(
        page.locator('[class*="headerTitle"]').filter(has_text="Создать слайд")
    ).to_be_visible(timeout=20_000)


def _attach_fixture(page: Page) -> None:
    file_input = page.locator('input#fileInput[type="file"]')
    expect(file_input).to_be_attached(timeout=15_000)
    file_input.set_input_files(str(FIXTURE))
    expect(page.get_by_text(FIXTURE.name, exact=True)).to_be_visible(timeout=30_000)
    # PPTX разбирается в браузере; пока разбор не завершён, пайплайн генерации не стартует.
    page.wait_for_timeout(6_000)


def _submit_prompt(page: Page, prompt_text: str) -> None:
    prompt = page.locator("textarea#editContent")
    expect(prompt).to_be_visible(timeout=15_000)
    prompt.fill(prompt_text)
    submit = page.locator("#guide-create-presentation-btn")
    expect(submit).to_be_enabled(timeout=15_000)
    # Дать React-состоянию зафиксировать текст до отправки.
    page.wait_for_timeout(1_000)
    submit.click()
    # Фоновая вкладка троттлит JS-таймеры пайплайна генерации.
    page.bring_to_front()


@allure.feature("Editor AI source slide scope")
@allure.story("AI-SOURCE-SLIDE-SCOPE-001: в запрос генерации уходит только выбранный исходный слайд")
@pytest.mark.ai
def test_source_slide_scope_isolates_requested_slide(authed_page: Page, ui_base_url, ui_presentation_id):
    """Задача 27586: генерация слайда по конкретному слайду источника.

    Ожидание: тело запроса к модели содержит текст и таблицу слайда 3 и не
    содержит содержимое слайдов 1, 2 и 4, а бинарный PPTX не отправляется.
    """
    bodies = _capture_llm_bodies(authed_page)
    _open_create_slide_modal(authed_page, ui_base_url, ui_presentation_id)
    _attach_fixture(authed_page)
    _submit_prompt(
        authed_page,
        "Создай один слайд на основе только 3 слайда приложенной презентации",
    )

    scope_bodies = [body for body in bodies if SCOPE_REQUEST_MARKER in body]
    assert scope_bodies, (
        "Ожидался запрос определения области исходных слайдов "
        f"({SCOPE_REQUEST_MARKER}), запросов к LLM: {len(bodies)}"
    )

    _wait_for_body(authed_page, bodies, TARGET_BODY_MARKER)
    generation_bodies = [body for body in bodies if TARGET_BODY_MARKER in body]
    assert generation_bodies, "Запрос генерации с содержимым выбранного слайда не найден"

    for body in generation_bodies:
        for slide_label, marker in FOREIGN_MARKERS.items():
            assert marker not in body, (
                f"Содержимое {slide_label} попало в запрос генерации: маркер {marker!r}. "
                "Область видимости исходных слайдов не ограничена выбранным слайдом"
            )
        for title in FOREIGN_TITLES:
            assert title not in body, (
                f"Заголовок {title!r} чужого исходного слайда попал в запрос генерации"
            )
        assert ZIP_SIGNATURE not in body, (
            "Бинарный PPTX отправлен в модель: через файловый путь доступны все слайды источника"
        )

    assert any(TARGET_TABLE_MARKER in body for body in generation_bodies), (
        f"Данные таблицы выбранного слайда ({TARGET_TABLE_MARKER!r}) не попали в запрос генерации"
    )


@allure.feature("Editor AI source slide scope")
@allure.story("AI-SOURCE-SLIDE-SCOPE-002: запрос по всей презентации сохраняет полный состав слайдов")
@pytest.mark.ai
def test_source_slide_scope_all_slides_keeps_full_source(authed_page: Page, ui_base_url, ui_presentation_id):
    """Контрольный сценарий: весь источник остаётся доступным целиком.

    Проверка доказывает, что oracle умеет видеть содержимое всех слайдов и что
    ограничение области применяется только к адресному запросу слайда.
    """
    bodies = _capture_llm_bodies(authed_page)
    _open_create_slide_modal(authed_page, ui_base_url, ui_presentation_id)
    _attach_fixture(authed_page)
    _submit_prompt(
        authed_page,
        "Создай один слайд на основе всей приложенной презентации",
    )

    _wait_for_body(authed_page, bodies, TARGET_BODY_MARKER)
    generation_bodies = [body for body in bodies if TARGET_BODY_MARKER in body]
    assert generation_bodies, "Запрос генерации с содержимым источника не найден"

    for marker in ALL_BODY_MARKERS:
        assert any(marker in body for body in generation_bodies), (
            f"Маркер {marker!r} источника не попал в запрос генерации: "
            "запрос по всей презентации потерял часть слайдов"
        )


@allure.feature("Editor AI source slide scope")
@allure.story("AI-SOURCE-SLIDE-SCOPE-003: несуществующий исходный слайд даёт понятную ошибку")
@pytest.mark.ai
def test_source_slide_scope_missing_slide_reports_error(
    authed_page: Page, ui_base_url, ui_presentation_id
):
    """Задача 27586: ссылка на отсутствующий слайд не должна молча генерировать что-то другое.

    Ожидание: интерфейс показывает ошибку определения исходных слайдов, а
    запрос генерации с содержимым источника не уходит.
    """
    bodies = _capture_llm_bodies(authed_page)
    _open_create_slide_modal(authed_page, ui_base_url, ui_presentation_id)
    _attach_fixture(authed_page)
    _submit_prompt(
        authed_page,
        "Создай один слайд на основе 99 слайда приложенной презентации",
    )

    texts = _wait_for_alert_text(authed_page, SCOPE_ERROR_TEXTS, timeout_s=90)
    assert any(
        expected in text for text in texts for expected in SCOPE_ERROR_TEXTS
    ), f"Ожидалась ошибка определения исходных слайдов, получено: {texts}"

    assert not any(TARGET_BODY_MARKER in body for body in bodies), (
        "После ошибки определения исходных слайдов запрос генерации всё равно ушёл"
    )
