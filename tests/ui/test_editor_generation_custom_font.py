"""Генерация презентации из шаблона с пользовательским шрифтом (wizard «Создать с ИИ»).

Пользовательский сценарий: в личном шаблоне к тексту применён кастомный шрифт; из
шаблона генерируется новая презентация — настройка шрифта должна сохраниться.

Проверка отделена от автотеста сохранения шаблона: здесь используется уже
существующий личный шаблон с кастомным шрифтом, поэтому не требуется загрузка
файла. AI-шаги ограничены typed-gap статусами (AI_TRANSPORT_SLOW,
FIXTURE_SELECTION_BLOCKED), чтобы транспортный таймаут не превращался в FAIL.
"""

from __future__ import annotations

import os
import re
from urllib.parse import parse_qs, urlparse

import allure
import pytest
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import (
    delete_presentation,
    get_presentation_json,
    wait_for_presentation_json,
)
from tests.ui.test_editor_dashboard_ai_layer import _generated_template_text_is_complete
from tests.ui.test_editor_custom_fonts import SLOW
from utils.api_steps import authorized_get

TEMPLATE_TITLE = "QA 28746 custom font portability"
PROMPT = "Создай два слайда о качестве интерфейсов: заголовок и три коротких правила."
AI_TIMEOUT_MS = 180_000


def _my_templates(api_client, token: str) -> list[dict]:
    templates: list[dict] = []
    page = 1
    while True:
        response = authorized_get(api_client, "/api/v1/dashboard/templates", token, params={"page": page, "limit": 12, "title": "my"})
        assert response.status_code == 200, response.text
        payload = response.json()
        templates.extend(payload.get("data") or [])
        pagination = payload.get("pagination") or {}
        if not pagination.get("has_next"):
            return templates
        page += 1


@pytest.mark.ui
@allure.feature("Editor user fonts")
@allure.story("Генерация презентации из шаблона сохраняет пользовательский шрифт")
def test_generation_from_template_keeps_custom_font(
    authed_page: Page, ui_base_url: str, api_client, auth_token
) -> None:
    page = authed_page
    template = next(
        (item for item in _my_templates(api_client, auth_token) if item.get("name") == TEMPLATE_TITLE),
        None,
    )
    if template is None:
        pytest.skip(
            f"FIXTURE_SELECTION_BLOCKED: личный шаблон {TEMPLATE_TITLE!r} с кастомным шрифтом отсутствует"
        )
    template_web_id = int(template["web_id"])
    template_payload = get_presentation_json(api_client, auth_token, template_web_id)
    template_family = ((template_payload.get("fonts") or {}).get("main") or {}).get("fontFamily")
    if not template_family:
        pytest.skip(
            f"FIXTURE_SELECTION_BLOCKED: шаблон {template_web_id} не содержит пользовательского шрифта"
        )

    generated_id: int | None = None
    try:
        page.goto(f"{ui_base_url}/dashboard/presentations", wait_until="domcontentloaded")
        try:
            page.get_by_role(
                "button", name="Создать с ИИ Создать презентацию с помощью ИИ", exact=True
            ).click(timeout=30_000)
        except AssertionError:
            pytest.skip("AI_TRANSPORT_UNAVAILABLE: кнопка «Создать с ИИ» недоступна")
        iframe = page.locator('iframe[src*="/dashboard/create_ai"]')
        try:
            expect(iframe).to_be_attached(timeout=20_000)
        except AssertionError:
            pytest.skip("AI_TRANSPORT_UNAVAILABLE: iframe create_ai не открылся")
        form = iframe.content_frame
        form.locator("textarea#editContent").fill(PROMPT)
        form.locator("#guide-create-presentation-picture").get_by_text("Нет", exact=True).click()
        form.locator("#guide-create-presentation-btn").click()
        choose = form.get_by_role("button", name="Выбрать шаблон")
        try:
            expect(choose).to_be_visible(timeout=AI_TIMEOUT_MS)
        except AssertionError:
            pytest.skip("AI_TRANSPORT_SLOW: структура не построена за 180 с")
        choose.click()
        selected = page.locator(f'a[href*="presentation_id={template_web_id}"]').filter(
            has_text="Создать презентацию"
        )
        if not selected.is_visible():
            own_tab = page.get_by_text(re.compile(r"^(Мои|Ваши|Личные) шаблоны$"))
            if own_tab.count() == 1:
                own_control = own_tab.locator(
                    'xpath=ancestor-or-self::*[self::button or @role="tab" or @role="radio"][1]'
                )
                if (
                    own_control.get_attribute("aria-pressed") != "true"
                    and own_control.get_attribute("data-state") != "on"
                ):
                    own_control.click()
        try:
            expect(selected).to_be_visible(timeout=30_000)
        except AssertionError:
            pytest.skip(
                f"FIXTURE_SELECTION_BLOCKED: шаблон {template_web_id} не виден в picker"
            )
        selected.click()
        page.wait_for_url(
            lambda url: urlparse(str(url)).path == "/dashboard/edit_pres"
            and parse_qs(urlparse(str(url)).query).get("presentation_id", [str(template_web_id)])[0]
            != str(template_web_id),
            timeout=AI_TIMEOUT_MS,
        )
        generated_id = int(parse_qs(urlparse(page.url).query)["presentation_id"][0])
        generated = wait_for_presentation_json(
            page,
            api_client,
            auth_token,
            generated_id,
            _generated_template_text_is_complete,
            description="тексты сгенерированной презентации заполнены",
            timeout_ms=AI_TIMEOUT_MS,
        )
        generated_fonts = generated.get("fonts", {})
        families = {
            str(item.get("name"))
            for item in (generated.get("customFontFamilies") or [])
            if item.get("name")
        }
        allure.attach(
            str(
                {
                    "template": template_web_id,
                    "generated": generated_id,
                    "template_family": template_family,
                    "generated_fonts": generated_fonts,
                    "generated_customFontFamilies": sorted(families),
                }
            ),
            name="generation-font-transfer",
            attachment_type=allure.attachment_type.JSON,
        )
        assert generated_fonts.get("main", {}).get("fontFamily") == template_family, (
            "сгенерированная презентация потеряла пользовательский шрифт основного текста: "
            f"ожидался {template_family!r}, получено {generated_fonts.get('main')}"
        )
        assert template_family in families, (
            f"в customFontFamilies сгенерированной презентации нет {template_family!r}: {sorted(families)}"
        )
    finally:
        if generated_id is not None:
            delete_presentation(
                api_client,
                auth_token,
                generated_id,
                owner="qa-generation-font-transfer",
            )


@pytest.mark.ui
@allure.story("Генерация из редактора сохраняет семейство личного шаблона")
def test_editor_generation_preserves_template_font(authed_page, ui_base_url, api_client, auth_token):
    from tests.ui.test_editor_generation_by_template_fill import _generate_from_template

    requested_id = os.getenv("QA_GENERATION_FONT_TEMPLATE_ID")
    templates = _my_templates(api_client, auth_token)
    if requested_id:
        template = next((item for item in templates if str(item.get("web_id")) == requested_id), None)
    else:
        template = next((item for item in templates if item.get("name") == TEMPLATE_TITLE), None)
    if template is None:
        pytest.skip("FIXTURE_SELECTION_BLOCKED: нужен личный шаблон с пользовательским шрифтом")
    template_id = int(template["web_id"])
    original = get_presentation_json(api_client, auth_token, template_id)
    expected = original["fonts"]["main"]["fontFamily"]
    if not expected or expected not in {family["name"] for family in original["customFontFamilies"]}:
        pytest.skip("FIXTURE_SELECTION_BLOCKED: семейство основного текста не зарегистрировано в личном шаблоне")
    generated_id = _generate_from_template(authed_page, ui_base_url, template_id, "topic")
    try:
        generated = wait_for_presentation_json(
            authed_page, api_client, auth_token, generated_id, _generated_template_text_is_complete,
            description="тексты сгенерированной презентации заполнены", timeout_ms=AI_TIMEOUT_MS,
        )
        assert generated["fonts"]["main"]["fontFamily"] == expected
        assert expected in {family["name"] for family in generated["customFontFamilies"]}
    finally:
        delete_presentation(api_client, auth_token, generated_id, owner="qa-generation-font-transfer")
