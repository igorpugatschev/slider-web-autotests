"""UI-002 / UI-003: авторизация через реальную форму на /auth/login.

UI-002 (happy path): валидные креды → редирект с /auth/login + JWT в localStorage.
UI-003 (error path): невалидные креды → остаёмся на /auth/login + сервер вернул 401.
UI-014 (guard):       защищённые страницы без авторизации → редирект на /auth/login.

Локаторы scope-нем через login-форму (см. tests/ui/test_public_smoke.py
о ConnectModal в фоне DOM на /auth/*).
"""

import os
import re
from urllib.parse import urlsplit

import allure
import pytest
from playwright.sync_api import Browser, Page, expect

from utils.ui_runtime import validate_ui_credentials


def _login_form(page: Page):
    """Login-форма уникально определяется наличием password и Auth__submit
    БЕЗ agreement (тот есть только у register)."""
    return page.locator(
        "form:has(input[name='password']):has(button.Auth__submit)"
        ":not(:has(input[name='agreement']))"
    )


def _assert_exact_login_trio(page: Page):
    email = page.get_by_role("textbox", name="Электронная почта", exact=True)
    password = page.get_by_role("textbox", name="Пароль", exact=True)
    submit = page.get_by_role("button", name="Попробовать", exact=True)
    for locator in (email, password, submit):
        expect(locator).to_have_count(1)
        expect(locator).to_be_visible(timeout=10_000)
        expect(locator).to_be_enabled(timeout=10_000)
        locator.click(trial=True)
    return email, password, submit


@allure.feature("Public UI")
@allure.story("UI-002: успешный логин валидными кредами → редирект + JWT в localStorage")
def test_login_success(page: Page, server_5xx, ui_base_url):
    email = os.getenv("VALID_EMAIL", "")
    password = os.getenv("VALID_PASSWORD", "")
    if not email or not password:
        pytest.skip("VALID_EMAIL/VALID_PASSWORD не заданы")

    page.goto(f"{ui_base_url}/auth/login")
    form = _login_form(page)
    form.locator('input[name="email"]').fill(email)
    form.locator('input[name="password"]').fill(password)
    form.locator("button.Auth__submit").click()

    # Главный признак успеха — редирект с /auth/login.
    page.wait_for_url(lambda u: "/auth/login" not in u, timeout=15_000)
    assert "/auth/login" not in page.url, f"После логина остались на /auth/login: {page.url}"

    # JWT кладётся фронтом в localStorage сразу после успешного login.
    page.wait_for_function(
        "() => Boolean(localStorage.getItem('access_token'))", timeout=10_000
    )
    has_refresh = page.evaluate("Boolean(localStorage.getItem('refresh_token'))")
    assert has_refresh, "refresh_token не записан в localStorage"

    assert not server_5xx, f"5xx во время логина: {server_5xx}"


@allure.feature("Public UI")
@allure.story("UI-003: невалидные креды → 401 от /auth/login + остаёмся на странице")
def test_login_invalid_credentials(page: Page, server_5xx, ui_base_url):
    # Слушаем именно ответ /api/v1/auth/login — это устойчивее, чем текст ошибки в UI.
    auth_responses: list[int] = []
    page.on(
        "response",
        lambda r: auth_responses.append(r.status) if "/api/v1/auth/login" in r.url else None,
    )

    page.goto(f"{ui_base_url}/auth/login")
    form = _login_form(page)
    form.locator('input[name="email"]').fill("not-a-real-user@example.invalid")
    form.locator('input[name="password"]').fill("definitely-wrong-password-zzzz")
    form.locator("button.Auth__submit").click()

    # Ждём, пока сервер ответит на login.
    page.wait_for_function(
        "() => performance.getEntriesByType('resource').some(e => e.name.includes('/api/v1/auth/login'))",
        timeout=10_000,
    )
    # Небольшая пауза, чтобы listener успел дёрнуться (response event приходит после).
    page.wait_for_timeout(500)

    assert auth_responses, "Не было ответа от /api/v1/auth/login"
    assert any(s in (401, 422) for s in auth_responses), (
        f"Ожидали 401/422 от /auth/login на невалидные креды, получили: {auth_responses}"
    )
    # JWT в localStorage НЕ должен появиться.
    has_token = page.evaluate("Boolean(localStorage.getItem('access_token'))")
    assert not has_token, "access_token появился в localStorage при неуспешном логине"
    # И URL не должен смениться.
    assert "/auth/login" in page.url, f"Ушли с /auth/login при неуспешном логине: {page.url}"
    assert not server_5xx, f"5xx на /auth/login: {server_5xx}"


@allure.feature("Public UI")
@allure.story("UI-014: защищённые страницы редиректят гостя на /auth/login")
@pytest.mark.parametrize(
    "path",
    [
        "/dashboard/presentations",
        "/dashboard/edit_pres?presentation_id=3739",
    ],
)
def test_protected_pages_redirect_guest_to_login(page: Page, server_5xx, ui_base_url, path: str):
    page.goto(f"{ui_base_url}{path}")
    page.wait_for_url(re.compile(r"/auth/login"), timeout=15_000)

    assert "/auth/login" in page.url, (
        f"Гость не был перенаправлен на /auth/login при открытии {path}: {page.url}"
    )
    assert not server_5xx, f"5xx при guest redirect с {path}: {server_5xx}"


@allure.feature("Authed UI")
@allure.story("UI-018: авторизованный пользователь уходит с auth-страниц в dashboard")
@pytest.mark.parametrize(
    "path",
    [
        "/auth/login",
        "/auth/register",
        "/auth/forgot_password",
    ],
)
def test_authed_user_redirected_from_auth_pages(
    authed_page: Page,
    server_5xx,
    ui_base_url,
    path: str,
):
    response = authed_page.goto(f"{ui_base_url}{path}", wait_until="domcontentloaded")
    assert response is not None and response.status in (200, 302)

    authed_page.wait_for_url(re.compile(r"/dashboard"), timeout=15_000)
    assert "/dashboard" in authed_page.url, (
        f"Авторизованный пользователь не был перенаправлен в dashboard с {path}: "
        f"{authed_page.url}"
    )
    assert not server_5xx, f"5xx при authed redirect с {path}: {server_5xx}"


@allure.feature("Dashboard authentication")
@allure.story("DL-T13: TEST login, profile, dashboard and public logout converge")
def test_test_account_login_profile_dashboard_and_public_logout(
    browser: Browser, ui_base_url: str
) -> None:
    email_value, password_value = validate_ui_credentials(
        os.getenv("TEST_EMAIL"), os.getenv("TEST_PASSWORD")
    )
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    requests = {"login": 0, "profile": 0, "logout_document": 0, "mutations": 0}

    def observe(request) -> None:
        path = urlsplit(str(request.url)).path
        if request.method == "POST" and path == "/api/v1/auth/login":
            requests["login"] += 1
        elif request.method == "GET" and path == "/api/v1/user":
            requests["profile"] += 1
        elif request.method == "GET" and path == "/auth/logout":
            requests["logout_document"] += 1
        elif request.method not in {"GET", "HEAD", "OPTIONS"}:
            requests["mutations"] += 1

    page.on("request", observe)
    try:
        response = page.goto(
            f"{ui_base_url}/auth/login", wait_until="domcontentloaded"
        )
        assert response is not None and response.status == 200
        email, password, submit = _assert_exact_login_trio(page)
        email.fill(email_value)
        password.fill(password_value)
        with page.expect_response(
            lambda item: urlsplit(item.url).path == "/api/v1/user",
            timeout=15_000,
        ) as profile_response_info:
            submit.click()
        page.wait_for_url(
            re.compile(r"^https://[^/?#]+/dashboard/[^?#]*(?:[?#].*)?$"),
            timeout=15_000,
        )
        profile_response = profile_response_info.value
        assert profile_response.status == 200
        profile_payload = profile_response.json()
        profile_data = (
            profile_payload.get("data") if isinstance(profile_payload, dict) else None
        )
        assert isinstance(profile_data, dict)
        assert profile_data.get("email") == email_value
        assert urlsplit(page.url).path.startswith("/dashboard/")

        logout = page.goto(
            f"{ui_base_url}/auth/logout", wait_until="domcontentloaded"
        )
        assert logout is not None and logout.status == 200
        page.wait_for_url(
            re.compile(r"^https://[^/?#]+/auth/login/?(?:[?#].*)?$"),
            timeout=15_000,
        )
        _assert_exact_login_trio(page)
        assert requests["login"] == 1
        assert requests["profile"] >= 1
        assert requests["logout_document"] == 1
        assert requests["mutations"] == 0
    finally:
        page.remove_listener("request", observe)
        page.close()
        context.close()
