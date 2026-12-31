"""Публичная часть Slider AI: smoke-тесты UI без авторизации.

Покрытие (UI-001..UI-006):
- /                     главная (homepage)
- /auth/login           форма входа
- /auth/register        форма регистрации
- /auth/forgot_password восстановление пароля
- /privacy-policy       политика конфиденциальности
- /blog                 публичная страница блога
- /templates            публичный каталог шаблонов
- /plans                публичная страница тарифов

Каждый тест проверяет:
- HTTP 200 (фикстура `server_5xx` ловит любые 5xx)
- Видимость ключевых элементов формы / контента
- Отсутствие критичных console.error (фикстура `console_errors`)

Локаторы: role/text/CSS — без data-testid (frontend пока не использует).
Когда фронт начнёт добавлять data-testid — заменить локаторы одним PR.

Особенности DOM: на /auth/* в фоне отрендерена скрытая ConnectModal
с полями name/company/email/phone. Поэтому селекторы по `input[name=email]`
без scope дают strict-mode violation. Scope-им через форму с password
(login/register) или через PasswordRestoration-секцию (forgot).
"""

import re
from urllib.parse import urlsplit

import allure
import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.concurrent_safe("readonly")


def _filter_critical(errors: list[str]) -> list[str]:
    """Игнорируем шум от CDN / сторонних метрик / favicons.

    Любая ошибка, не относящаяся к этим источникам, считается критичной.
    """
    noise_patterns = (
        "Failed to load resource",
        "favicon",
        "metrika",
        "yandex_metrika",
        "google-analytics",
        "gtag",
        "vk.com/rtrg",
        "ERR_BLOCKED_BY_CLIENT",
    )
    return [e for e in errors if not any(p in e for p in noise_patterns)]


def _assert_public_runtime_clean(
    page: Page,
    path: str,
    console_errors: list[str],
    server_5xx: list[str],
) -> None:
    body_text = page.locator("body").inner_text(timeout=10_000).strip()
    assert body_text, f"На {path} пустой body"
    assert not server_5xx, f"5xx on {path}: {server_5xx}"
    critical = _filter_critical(console_errors)
    assert not critical, f"Critical console errors on {path}: {critical}"


def _skip_if_optional_blog_unavailable(path: str, status: int) -> None:
    if path == "/blog" and status == 404:
        pytest.skip("NOT CONNECTED ON STAGE/TEST: /blog на olddev сейчас отвечает 404")


@allure.feature("Public UI")
@allure.story("UI-001: homepage загружается без 5xx, критичных console.error и CTA ведет в auth")
def test_homepage_loads(page: Page, console_errors, server_5xx, devtools_diagnostics):
    response = page.goto("/")
    assert response is not None and response.status == 200
    expect(page).to_have_title(re.compile("Slider", re.IGNORECASE))
    cta = page.get_by_role("link", name=re.compile(r"попробовать", re.IGNORECASE)).first
    expect(cta).to_be_visible()
    expect(cta).to_have_attribute("href", re.compile(r"/auth/(login|register)|/dashboard"))
    cta.click()
    expect(page).to_have_url(re.compile(r"/auth/(login|register)|/dashboard"), timeout=10_000)
    assert not server_5xx, f"5xx responses on /: {server_5xx}"
    assert not _filter_critical(console_errors), (
        f"Critical console errors on /: {_filter_critical(console_errors)}"
    )
    devtools_diagnostics.capture_metrics()


@allure.feature("Public UI")
@allure.story("UI-002: /auth/login — видны поля email, password и кнопка submit")
def test_login_form_visible(page: Page, server_5xx):
    response = page.goto("/auth/login")
    assert response is not None and response.status == 200
    # На странице несколько форм с input[name=email] (ConnectModal в фоне).
    # Login-форма уникально определяется наличием password и Auth__submit
    # без agreement (тот есть только у register).
    form = page.locator(
        "form:has(input[name='password']):has(button.Auth__submit):not(:has(input[name='agreement']))"
    )
    expect(form).to_have_count(1)
    expect(form.locator('input[name="email"]')).to_be_visible()
    expect(form.locator('input[name="password"]')).to_be_visible()
    expect(form.locator("button.Auth__submit")).to_be_visible()
    expect(page.get_by_role("link", name=re.compile(r"восстанов", re.IGNORECASE))).to_have_attribute(
        "href", re.compile(r"/auth/forgot_password")
    )
    # Google auth is intentionally disabled on olddev: current legal/product
    # contract allows only Russian OAuth providers.
    oauth_buttons = page.get_by_role("button", name=re.compile(r"(яндекс|вконтакте)", re.IGNORECASE))
    expect(oauth_buttons).to_have_count(2)
    expect(page.get_by_role("button", name=re.compile(r"google", re.IGNORECASE))).to_have_count(0)
    assert not server_5xx, f"5xx on /auth/login: {server_5xx}"


@allure.feature("Public UI")
@allure.story("UI-003: /auth/register — видны name, email, password, agreement")
def test_register_form_visible(page: Page, server_5xx):
    response = page.goto("/auth/register")
    assert response is not None and response.status == 200
    # Register-форма — единственная с agreement checkbox.
    form = page.locator("form:has(input[name='agreement'])")
    expect(form).to_have_count(1)
    expect(form.locator('input[name="name"]')).to_be_visible()
    expect(form.locator('input[name="email"]')).to_be_visible()
    expect(form.locator('input[name="password"]')).to_be_visible()
    # checkbox стилизован через label, проверяем attached
    expect(form.locator('input[name="agreement"]')).to_be_attached()
    assert not server_5xx, f"5xx on /auth/register: {server_5xx}"


@allure.feature("Public UI")
@allure.story("UI-004: /auth/forgot_password — виден email и кнопка submit")
def test_forgot_password_form_visible(page: Page, server_5xx):
    response = page.goto("/auth/forgot_password")
    assert response is not None and response.status == 200
    # Восстановление — единственная видимая форма с email и БЕЗ password/phone
    # (ConnectModal в фоне имеет phone, register/login имеют password).
    form = page.locator(
        "form:has(input[name='email']):not(:has(input[name='password'])):not(:has(input[name='phone']))"
    )
    expect(form).to_have_count(1)
    expect(form.locator('input[name="email"]')).to_be_visible()
    expect(form.locator("button[type='submit']")).to_be_visible()
    assert not server_5xx, f"5xx on /auth/forgot_password: {server_5xx}"


@allure.feature("Public UI")
@allure.story("UI-005: /privacy-policy — открывается, есть текстовый контент")
def test_privacy_policy_loads(page: Page, server_5xx):
    response = page.goto("/privacy-policy")
    assert response is not None and response.status == 200
    expect(page.locator("h1, h2").first).to_be_visible()
    assert not server_5xx, f"5xx on /privacy-policy: {server_5xx}"


@allure.feature("Public UI")
@allure.story("UI-005b: публичные каталожные страницы открываются без 5xx и console.error")
@pytest.mark.parametrize("path", ["/templates", "/plans", "/blog"])
def test_public_catalog_pages_load(page: Page, path: str, console_errors, server_5xx):
    response = page.goto(path)
    assert response is not None
    _skip_if_optional_blog_unavailable(path, response.status)
    assert response.status == 200
    page.wait_for_load_state("domcontentloaded")

    body_text = page.locator("body").inner_text(timeout=10_000).strip()
    assert len(body_text) >= 100, f"На {path} слишком мало видимого текста"

    _assert_public_runtime_clean(page, path, console_errors, server_5xx)


@allure.feature("Public UI")
@allure.story("UI-015: header navigation ведёт на публичные разделы и auth/dashboard CTA")
@pytest.mark.parametrize(
    "link_name,expected_url",
    [
        (re.compile(r"шаблоны", re.I), re.compile(r"/templates")),
        (re.compile(r"блог", re.I), re.compile(r"/blog")),
        (re.compile(r"лицензии", re.I), re.compile(r"/plans")),
        (
            re.compile(r"личный кабинет|попробовать", re.I),
            re.compile(r"/auth/login|/dashboard"),
        ),
    ],
)
def test_public_header_navigation(
    page: Page,
    link_name: re.Pattern,
    expected_url: re.Pattern,
    console_errors,
    server_5xx,
):
    response = page.goto("/")
    assert response is not None and response.status == 200
    page.wait_for_load_state("domcontentloaded")

    link = page.get_by_role("link", name=link_name).first
    expect(link).to_be_visible(timeout=10_000)
    href = link.get_attribute("href") or ""
    assert expected_url.search(href), f"Header link href не совпал с ожиданием: {href!r}"

    link.click()
    expect(page).to_have_url(expected_url, timeout=10_000)
    if "/blog" in page.url:
        response = page.reload(wait_until="domcontentloaded")
        assert response is not None
        _skip_if_optional_blog_unavailable("/blog", response.status)
    _assert_public_runtime_clean(page, page.url, console_errors, server_5xx)


@allure.feature("Public UI")
@allure.story("UI-016: cookie banner не мешает публичной странице")
def test_cookie_banner_can_be_closed_or_is_absent(page: Page, console_errors, server_5xx):
    response = page.goto("/")
    assert response is not None and response.status == 200
    page.wait_for_load_state("domcontentloaded")

    ok_button = page.get_by_role("button", name=re.compile(r"^ok$", re.I)).first
    if ok_button.is_visible(timeout=2_000):
        ok_button.click()
        expect(ok_button).to_be_hidden(timeout=5_000)
    else:
        banner_text = page.get_by_text(re.compile(r"cookie|куки|cookies", re.I)).first
        if not banner_text.is_visible(timeout=1_000):
            pytest.skip("Cookie banner не появился в fresh context на olddev")

    main_cta = page.get_by_role("link", name=re.compile(r"попробовать", re.I)).first
    expect(main_cta).to_be_visible(timeout=10_000)
    _assert_public_runtime_clean(page, "/", console_errors, server_5xx)


@allure.feature("Public UI")
@allure.story("UI-017: footer/header содержит ключевые внешние и внутренние ссылки")
def test_public_key_links_present(page: Page, console_errors, server_5xx):
    response = page.goto("/")
    assert response is not None and response.status == 200
    page.wait_for_load_state("domcontentloaded")

    expected_hrefs = (
        "mailto:info@example.com",
        "vk.com",
        "t.me",
        "rutube.ru",
        "/privacy-policy",
        "soglasie",
    )
    anchors = page.locator("a[href]")
    hrefs = [anchors.nth(i).get_attribute("href") or "" for i in range(anchors.count())]
    for expected_href in expected_hrefs:
        assert any(expected_href in href for href in hrefs), (
            f"Не найдена ссылка с href containing {expected_href!r}. "
            f"Доступные href: {hrefs}"
        )

    internal_hrefs = [
        href for href in hrefs if href.startswith("/") and not href.startswith("//")
    ]
    assert all(href.strip() for href in internal_hrefs), "Найдена пустая внутренняя ссылка"

    internal_response = page.goto("/privacy-policy")
    assert internal_response is not None and internal_response.status == 200
    page.wait_for_load_state("domcontentloaded")

    _assert_public_runtime_clean(page, "/privacy-policy", console_errors, server_5xx)


@allure.feature("Public UI")
@allure.story("UI-006: каждая публичная страница имеет h1/h2 с осмысленным заголовком")
@pytest.mark.parametrize(
    "path,heading_pattern",
    [
        # На /auth/login текущий olddev copy использует общий заголовок
        # "Добро пожаловать"; прежний "Вход" тоже остается валидным contract.
        ("/auth/login", re.compile(r"добро пожалов|вход", re.I)),
        # На /auth/register сейчас h1 = "Добро пожаловать" (не "Регистрация") —
        # фиксируем фактическое поведение, при ребрендинге фронта обновить.
        ("/auth/register", re.compile(r"добро пожалов|регистр", re.I)),
        # На /auth/forgot_password h2 = "Восставновление пароля" (опечатка
        # в контенте сайта — не наша зона ответственности).
        ("/auth/forgot_password", re.compile(r"восстан|парол", re.I)),
    ],
)
def test_public_page_heading(page: Page, path: str, heading_pattern: re.Pattern):
    response = page.goto(path)
    assert response is not None and response.status == 200
    page.wait_for_load_state("domcontentloaded")
    headings = page.locator("h1, h2").all_text_contents()
    matches = [h for h in headings if heading_pattern.search(h)]
    assert matches, (
        f"На {path} не найдено h1/h2 по pattern '{heading_pattern.pattern}', "
        f"получены заголовки: {headings}"
    )


@allure.feature("Public UI")
@allure.story("DL-T25: invalid corporate email is blocked by native validation")
def test_corporate_invalid_email_is_client_blocked_without_submit(page: Page):
    response = page.goto("/corporateoffer", wait_until="domcontentloaded")
    assert response is not None and response.status == 200

    name = page.get_by_role("textbox", name="Имя*", exact=True)
    company = page.get_by_role("textbox", name="Компания*", exact=True)
    email = page.get_by_role("textbox", name="Электронная почта*", exact=True)
    phone = page.get_by_role("textbox", name="Телефон*", exact=True)
    submit = page.get_by_role("button", name="Отправить", exact=True)
    controls = (name, company, email, phone, submit)
    for control in controls:
        expect(control).to_have_count(1)
        expect(control).to_be_visible(timeout=10_000)
        expect(control).to_be_enabled(timeout=10_000)
        control.click(trial=True)

    expect(email).to_have_attribute("type", "email")
    expect(email).to_have_attribute("required", "")
    name.fill("Synthetic Test Name")
    company.fill("Synthetic Test Company")
    email.fill("invalid-email-format")
    phone.fill("00000000000")

    mutation_requests: list[tuple[str, str]] = []

    def observe(request) -> None:
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            mutation_requests.append(
                (request.method.upper(), urlsplit(str(request.url)).path)
            )

    page.on("request", observe)
    try:
        baseline = len(mutation_requests)
        submit.click()
        expect(email).to_be_focused(timeout=10_000)
        assert urlsplit(page.url).path == "/corporateoffer"
        for control in controls:
            expect(control).to_be_visible()
        assert len(mutation_requests) == baseline
    finally:
        page.remove_listener("request", observe)
