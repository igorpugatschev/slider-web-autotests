"""Product readiness для QA content-account перед task-specific UI probes."""

from __future__ import annotations

import os

import allure
from playwright.sync_api import Page, expect

from tests.ui.editor_content_helpers import get_presentation_json, open_editor


def _required_content_id(variable: str) -> int:
    raw_value = os.getenv(variable, "").strip()
    assert raw_value.isdigit(), f"{variable} должен содержать числовой ID"
    return int(raw_value)


@allure.feature("QA content readiness")
@allure.story("Настроенная презентация доступна content-account")
def test_content_account_can_read_configured_presentation(
    api_client,
    content_auth_token,
):
    presentation_id = _required_content_id("QA_CONTENT_PRESENTATION_ID")

    payload = get_presentation_json(api_client, content_auth_token, presentation_id)

    assert payload.get("isTemplate") is not True
    assert isinstance(payload.get("slides"), list)


@allure.feature("QA content readiness")
@allure.story("Настроенный шаблон доступен content-account")
def test_content_account_can_read_configured_template(
    api_client,
    content_auth_token,
):
    template_id = _required_content_id("QA_CONTENT_TEMPLATE_ID")

    payload = get_presentation_json(api_client, content_auth_token, template_id)

    assert payload.get("isTemplate") is True
    assert isinstance(payload.get("slides"), list)


@allure.feature("QA content readiness")
@allure.story("Шаблон открывается в editor template mode")
def test_content_account_can_open_configured_template_in_editor(
    content_authed_page: Page,
    ui_base_url: str,
):
    template_id = _required_content_id("QA_CONTENT_TEMPLATE_ID")

    failures, _console = open_editor(
        content_authed_page,
        f"{ui_base_url}/dashboard/edit_web_template?presentation_id={template_id}",
    )

    expect(content_authed_page.locator("[class*='editor']").first).to_be_visible(
        timeout=20_000
    )
    assert "/auth/login" not in content_authed_page.url
    assert not failures


@allure.feature("QA content readiness")
@allure.story("Disposable-шаблон проходит duplicate/read/cleanup lifecycle")
def test_content_account_disposable_template_is_readable(
    api_client,
    content_auth_token,
    content_disposable_template: int,
):
    payload = get_presentation_json(
        api_client,
        content_auth_token,
        content_disposable_template,
    )

    assert payload.get("isTemplate") is True
    assert isinstance(payload.get("slides"), list)


@allure.feature("QA content readiness")
@allure.story("Disposable-презентация проходит create/read/cleanup lifecycle")
def test_content_account_disposable_presentation_is_readable(
    api_client,
    content_auth_token,
    content_disposable_presentation: int,
):
    payload = get_presentation_json(
        api_client,
        content_auth_token,
        content_disposable_presentation,
    )

    assert payload.get("isTemplate") is not True
    assert isinstance(payload.get("slides"), list) and payload["slides"]
