from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import os
import re
from urllib.parse import parse_qs, urlsplit

import allure
import pytest
from playwright.sync_api import Browser, Page, expect

from clients.api_client import APIClient
from models.dashboard import DashboardTemplatesResponse
from utils.team_lifecycle import project_user_profile
from utils.auth import login_access_token
from utils.ui_runtime import validate_ui_credentials
from utils.api_steps import authorized_get


TEMPLATES_PATH = "/api/v1/dashboard/templates"


def _require(condition: bool, message: str) -> None:
    if not condition:
        pytest.fail(message, pytrace=False)


def _normalize_ws(value: str) -> str:
    """Схлопывает пробелы: HTML отдаёт innerText уже с нормализованными пробелами."""
    return re.sub(r"\s+", " ", value).strip()


def _assert_actionable(locator) -> None:
    expect(locator).to_have_count(1)
    expect(locator).to_be_visible(timeout=10_000)
    expect(locator).to_be_enabled(timeout=10_000)
    locator.click(trial=True)


@contextmanager
def _fresh_role_page(
    browser: Browser,
    browser_context_args: dict[str, object],
    ui_base_url: str,
    *,
    email_variable: str,
    password_variable: str,
    license_class: str,
):
    email, password = validate_ui_credentials(
        os.getenv(email_variable), os.getenv(password_variable)
    )
    with APIClient() as client:
        token = login_access_token(
            client,
            email_variable=email_variable,
            password_variable=password_variable,
            role_label=f"role fixture {email_variable}",
            on_missing="fail",
        )
        profile_response = authorized_get(client, "/api/v1/user", token)
        profile = project_user_profile(
            profile_response.status_code, profile_response.json()
        )
        _require(profile.license_class == license_class, "fixture license mismatch")
        _require(profile.role_class is None, "NO_TEAM fixture required")

        context = browser.new_context(**browser_context_args)
        page = context.new_page()
        try:
            response = page.goto(
                f"{ui_base_url}/auth/login", wait_until="domcontentloaded"
            )
            _require(
                response is not None and response.status == 200,
                "public login page unavailable",
            )
            email_input = page.get_by_role(
                "textbox", name="Электронная почта", exact=True
            )
            password_input = page.get_by_role("textbox", name="Пароль", exact=True)
            submit = page.get_by_role("button", name="Попробовать", exact=True)
            for locator in (email_input, password_input, submit):
                _assert_actionable(locator)
            email_input.fill(email)
            password_input.fill(password)
            with page.expect_response(
                lambda item: urlsplit(item.url).path == "/api/v1/user",
                timeout=15_000,
            ) as browser_profile_info:
                submit.click()
            page.wait_for_url(
                re.compile(r"^https://[^/?#]+/dashboard/[^?#]*(?:[?#].*)?$"),
                timeout=15_000,
            )
            browser_profile_response = browser_profile_info.value
            browser_profile = project_user_profile(
                browser_profile_response.status, browser_profile_response.json()
            )
            _require(browser_profile == profile, "API/UI fixture identity mismatch")
            yield page, client, token
        finally:
            page.close()
            context.close()


@allure.feature("Dashboard plan role guards")
@allure.story("DL-T07: Free account public templates match natural API projection")
def test_free_no_team_public_templates_match_api_multiset_or_empty_terminal(
    browser: Browser, browser_context_args, ui_base_url: str
) -> None:
    with _fresh_role_page(
        browser,
        browser_context_args,
        ui_base_url,
        email_variable="TEST_EMAIL",
        password_variable="TEST_PASSWORD",
        license_class="Free",
    ) as (page, _client, _token):
        requests = {"templates_get": 0, "mutations": 0}

        def observe(request) -> None:
            parsed = urlsplit(str(request.url))
            if (
                request.method == "GET"
                and parsed.path == TEMPLATES_PATH
                and parse_qs(parsed.query).get("title") == ["slider"]
            ):
                requests["templates_get"] += 1
            elif request.method not in {"GET", "HEAD", "OPTIONS"}:
                requests["mutations"] += 1

        page.on("request", observe)
        try:
            dashboard = page.goto(
                f"{ui_base_url}/dashboard/presentations",
                wait_until="domcontentloaded",
            )
            _require(
                dashboard is not None and dashboard.status == 200,
                "dashboard unavailable",
            )
            templates_link = page.get_by_role("link", name="Шаблоны", exact=True)
            _assert_actionable(templates_link)
            with page.expect_response(
                lambda response: response.request.method == "GET"
                and urlsplit(response.url).path == TEMPLATES_PATH
                and parse_qs(urlsplit(response.url).query).get("title") == ["slider"],
                timeout=15_000,
            ) as templates_response_info:
                templates_link.click()
            response = templates_response_info.value
            _require(response.status == 200, "public templates status mismatch")
            payload = DashboardTemplatesResponse.model_validate(response.json())
            _require(payload.success is True, "public templates response failed")
            api_names = [item.name for item in (payload.data or [])]
            page.wait_for_url(
                re.compile(r"^https://[^/?#]+/dashboard/templates/?(?:[?#].*)?$"),
                timeout=15_000,
            )
            if api_names:
                headings = page.get_by_role("heading", level=3)
                expect(headings).to_have_count(len(api_names), timeout=15_000)
                _require(
                    Counter(_normalize_ws(text) for text in headings.all_inner_texts())
                    == Counter(_normalize_ws(name) for name in api_names),
                    "template API/UI multiset mismatch",
                )
            else:
                empty_terminal = page.get_by_text(
                    "У Вас пока нет презентаций", exact=True
                )
                expect(empty_terminal).to_have_count(1, timeout=15_000)
                expect(empty_terminal).to_be_visible()
            _require(
                requests == {"templates_get": 1, "mutations": 0},
                "templates request budget mismatch",
            )
        finally:
            page.remove_listener("request", observe)
