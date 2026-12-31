"""UI-006: responsive-проверка ПУБЛИЧНОЙ части на трёх viewport.

Скоуп — только публичные страницы:
- `/`                  — главная
- `/auth/login`        — форма входа
- `/privacy-policy`    — политика

Дашборд и редактор Slider AI поддерживают ТОЛЬКО ПК (десктоп), мобильную
версию для них не делают — поэтому в этот тест они НЕ входят и не должны.

Что проверяем для каждого (viewport × страница):
- Страница рендерится без 5xx (фикстура `server_5xx`)
- Виден хотя бы один h1/h2 (контент дошёл до DOM, а не белый экран)
- Нет критичных console.error (фильтр шума — общий с test_public_smoke)

Локаторы скоуп-нем как в test_public_smoke.py (на /auth/* в фоне есть
ConnectModal, поэтому без scope получим strict-mode violation).
"""

import re

import allure
import pytest
from playwright.sync_api import Page, expect

VIEWPORTS = {
    "mobile": {"width": 375, "height": 812},   # iPhone X
    "tablet": {"width": 768, "height": 1024},  # iPad portrait
    "desktop": {"width": 1920, "height": 1080}, # LAND-016: широкий десктоп
}

# Только публичные страницы. Дашборд/редактор — desktop-only, в этот тест НЕ входят.
PAGES = ["/", "/auth/login", "/privacy-policy"]

CONSOLE_NOISE = (
    "Failed to load resource",
    "favicon",
    "metrika",
    "yandex_metrika",
    "google-analytics",
    "gtag",
    "vk.com/rtrg",
    "ERR_BLOCKED_BY_CLIENT",
)


def _filter_critical(errors: list[str]) -> list[str]:
    return [e for e in errors if not any(p in e for p in CONSOLE_NOISE)]


def _assert_no_horizontal_overflow(page: Page):
    """Публичные страницы не должны требовать горизонтальный scroll на целевых viewport."""
    metrics = page.evaluate(
        """() => ({
            scrollWidth: document.documentElement.scrollWidth,
            clientWidth: document.documentElement.clientWidth,
        })"""
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, (
        f"Горизонтальный overflow: scrollWidth={metrics['scrollWidth']}, "
        f"clientWidth={metrics['clientWidth']}"
    )


@allure.feature("Public UI")
@allure.story("UI-006: публичные страницы рендерятся на mobile/tablet/desktop без 5xx")
@pytest.mark.parametrize("viewport_name,viewport", list(VIEWPORTS.items()))
@pytest.mark.parametrize("path", PAGES)
def test_public_page_responsive(
    page: Page, console_errors, server_5xx, path: str, viewport_name: str, viewport: dict
):
    page.set_viewport_size(viewport)
    response = page.goto(path)
    assert response is not None and response.status == 200
    page.wait_for_load_state("domcontentloaded")

    # Признак, что контент дошёл, а не белый экран:
    # на любой публичной странице должен быть хотя бы один h1/h2.
    expect(page.locator("h1, h2").first).to_be_visible(timeout=10_000)
    _assert_no_horizontal_overflow(page)

    assert not server_5xx, (
        f"5xx на {path} @ {viewport_name} ({viewport['width']}×{viewport['height']}): {server_5xx}"
    )
    assert not _filter_critical(console_errors), (
        f"Critical console errors на {path} @ {viewport_name}: {_filter_critical(console_errors)}"
    )


@allure.feature("Public UI")
@allure.story("UI-006a: на mobile (375×812) форма логина видна и кликабельна")
def test_login_form_usable_on_mobile(page: Page, server_5xx):
    page.set_viewport_size(VIEWPORTS["mobile"])
    response = page.goto("/auth/login")
    assert response is not None and response.status == 200
    form = page.locator(
        "form:has(input[name='password']):has(button.Auth__submit)"
        ":not(:has(input[name='agreement']))"
    )
    expect(form).to_have_count(1)
    # На mobile форма не должна быть свёрнутой/скрытой за burger-меню.
    expect(form.locator('input[name="email"]')).to_be_visible()
    expect(form.locator('input[name="password"]')).to_be_visible()
    expect(form.locator("button.Auth__submit")).to_be_visible()
    assert not server_5xx, f"5xx на /auth/login mobile: {server_5xx}"


@allure.feature("Public UI")
@allure.story("UI-006b: главная имеет читаемый h1 на всех трёх viewport")
@pytest.mark.parametrize("viewport_name,viewport", list(VIEWPORTS.items()))
def test_homepage_has_h1(page: Page, viewport_name: str, viewport: dict):
    page.set_viewport_size(viewport)
    response = page.goto("/")
    assert response is not None and response.status == 200
    page.wait_for_load_state("domcontentloaded")
    headings = page.locator("h1").all_text_contents()
    # Хотя бы один h1 с осмысленным текстом (не пустой, не пробелы).
    non_empty = [h.strip() for h in headings if h.strip()]
    assert non_empty, (
        f"На / @ {viewport_name} не найдено h1 с текстом, получено: {headings!r}"
    )
