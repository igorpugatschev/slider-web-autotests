"""UI-004: smoke авторизованной части — дашборд → открытие редактора презентации.

Авторизация — через session-scoped storage_state (см. tests/ui/conftest.py:auth_storage_state):
один реальный логин на сессию, дальше каждый тест получает уже залогиненный контекст.

Покрытие:
- /dashboard/presentations рендерит список карточек (≥1 ссылка на edit_pres)
- первые видимые карточки дашборда ведут на edit_pres с presentation_id
- Открытие редактора по прямому URL `/dashboard/edit_pres?presentation_id=<id>`
  загружается, появляется UI редактора (`[class*='editor']`), title = имя презентации,
  нет 5xx и нет неотфильтрованных console.error
- базовые toolbar-контролы редактора доступны по стабильным data-testid
"""

import re

import allure
from playwright.sync_api import Page, expect

# Известные «шумные» строки от SPA-редактора, которые НЕ являются багом.
EDITOR_NOISE = (
    "Failed to load resource",
    "Presentation not screenshots or presentation not user",
    "favicon",
    "metrika",
    "yandex_metrika",
    "google-analytics",
    "gtag",
    "vk.com/rtrg",
    "ERR_BLOCKED_BY_CLIENT",
    "[fonts-sync] failed to fetch google font",
    "[fonts-sync] failed to fetch user font",
    # Аналитика: CORS/WebSocket-ошибки Яндекс.Метрики в закрытом контуре
    # (в т.ч. локальный стенд без доступа к mc.yandex.ru).
    "mc.yandex.ru",
    # Кастомные шрифты пользователя: событие регистрации в браузере. Файлы шрифтов
    # отдаются отдельным статик-хостом; на стендах без них редактор продолжает работу.
    "[fonts-sync] failed to register font",
)

EDITOR_CARD_HREF_RE = re.compile(r"/dashboard/edit_pres\?presentation_id=\d+")
EDITOR_TOOL_TEST_IDS = (
    "debug-menu-button",
    "export-btn",
    "preview-button",
    "show-templates-btn",
)
DASHBOARD_SECTIONS = (
    "/dashboard/presentations",
    "/dashboard/templates",
    "/dashboard/team",
    "/dashboard/trash",
)
DASHBOARD_MENU_ITEMS = ("Презентации", "Шаблоны", "Команда", "Корзина")


def _filter_editor_errors(errors: list[str]) -> list[str]:
    return [e for e in errors if not any(p in e for p in EDITOR_NOISE)]


def _attach_runtime_watchers(page: Page) -> tuple[list[str], list[str]]:
    failures: list[str] = []
    console: list[str] = []
    page.on(
        "response",
        lambda r: failures.append(f"{r.status} {r.url}") if r.status >= 500 else None,
    )
    page.on(
        "console",
        lambda m: console.append(m.text) if m.type == "error" else None,
    )
    return failures, console


@allure.feature("Authed UI")
@allure.story("UI-004a: /dashboard/presentations показывает карточки презентаций")
def test_dashboard_lists_presentations(authed_page: Page, ui_base_url):
    failures, console = _attach_runtime_watchers(authed_page)

    response = authed_page.goto(f"{ui_base_url}/dashboard/presentations")
    assert response is not None and response.status == 200
    authed_page.wait_for_load_state("networkidle", timeout=20_000)

    cards = authed_page.locator("a[href*='/dashboard/edit_pres']")
    expect(cards.first).to_be_visible(timeout=10_000)
    assert cards.count() >= 1, "Не нашли ни одной карточки презентации на дашборде"

    checked_cards = 0
    for index in range(min(cards.count(), 5)):
        card = cards.nth(index)
        if not card.is_visible():
            continue
        href = card.get_attribute("href") or ""
        assert EDITOR_CARD_HREF_RE.search(href), (
            f"Карточка #{index + 1} ведёт не в editor URL с presentation_id: {href!r}"
        )
        checked_cards += 1
    assert checked_cards >= 1, "Не удалось проверить ни одной видимой карточки презентации"

    assert not failures, f"5xx на дашборде: {failures}"
    critical = _filter_editor_errors(console)
    assert not critical, f"Неотфильтрованные console.error на дашборде: {critical}"


@allure.feature("Authed UI")
@allure.story("UI-004b: редактор открывается по прямому URL — UI смонтирован, нет 5xx")
def test_editor_opens_by_direct_url(
    authed_page: Page,
    ui_base_url,
    ui_presentation_id,
    authed_devtools_diagnostics,
):
    failures, console = _attach_runtime_watchers(authed_page)

    response = authed_page.goto(
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={ui_presentation_id}"
    )
    assert response is not None and response.status == 200
    # networkidle на тяжёлом редакторе может не наступить — таймаут не падаем.
    try:
        authed_page.wait_for_load_state("networkidle", timeout=20_000)
    except Exception:
        pass

    # Главный признак, что React-редактор смонтировался: появился элемент *editor*.
    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)

    # Title редактора = название презентации (не дефолтный «Slider»).
    title = authed_page.title()
    assert title and "Slider" not in title, (
        f"Ожидали title = имя презентации, получили: {title!r}"
    )

    assert not failures, f"5xx в редакторе: {failures}"
    critical = _filter_editor_errors(console)
    assert not critical, f"Неотфильтрованные console.error в редакторе: {critical}"
    authed_devtools_diagnostics.capture_metrics()


@allure.feature("Authed UI")
@allure.story("UI-004d: toolbar редактора доступен по стабильным data-testid")
def test_editor_toolbar_controls_visible(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = _attach_runtime_watchers(authed_page)

    response = authed_page.goto(
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={ui_presentation_id}"
    )
    assert response is not None and response.status == 200
    try:
        authed_page.wait_for_load_state("networkidle", timeout=20_000)
    except Exception:
        pass

    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
    for test_id in EDITOR_TOOL_TEST_IDS:
        expect(authed_page.get_by_test_id(test_id)).to_be_visible(timeout=10_000)

    assert authed_page.locator("body").inner_text(timeout=10_000).strip(), (
        "Редактор загрузился как пустая страница"
    )
    assert not failures, f"5xx в редакторе при проверке toolbar: {failures}"
    critical = _filter_editor_errors(console)
    assert not critical, f"Неотфильтрованные console.error в toolbar smoke: {critical}"


@allure.feature("Authed UI")
@allure.story("UI-019: dashboard-разделы открываются без мутаций и показывают меню")
def test_dashboard_sections_navigation_smoke(authed_page: Page, ui_base_url):
    failures, console = _attach_runtime_watchers(authed_page)

    for path in DASHBOARD_SECTIONS:
        response = authed_page.goto(f"{ui_base_url}{path}", wait_until="domcontentloaded")
        assert response is not None and response.status in (200, 302), (
            f"Неожиданный status при открытии {path}: "
            f"{response.status if response else 'no response'}"
        )
        authed_page.wait_for_url(re.compile(r"/dashboard"), timeout=15_000)
        body_text = authed_page.locator("body").inner_text(timeout=10_000).strip()
        assert body_text, f"Dashboard раздел {path} загрузился с пустым body"
        for menu_item in DASHBOARD_MENU_ITEMS:
            expect(
                authed_page.get_by_text(re.compile(rf"^{re.escape(menu_item)}$", re.I)).first
            ).to_be_visible(timeout=10_000)

    assert not failures, f"5xx при навигации по dashboard: {failures}"
    critical = _filter_editor_errors(console)
    assert not critical, f"Неотфильтрованные console.error в dashboard navigation: {critical}"


@allure.feature("Authed UI")
@allure.story("UI-004e: preview/templates toolbar controls видимы и enabled")
def test_editor_safe_toolbar_actions_available(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = _attach_runtime_watchers(authed_page)

    response = authed_page.goto(
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={ui_presentation_id}",
        wait_until="domcontentloaded",
    )
    assert response is not None and response.status == 200
    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)

    preview_button = authed_page.get_by_test_id("preview-button")
    templates_button = authed_page.get_by_test_id("show-templates-btn")
    expect(preview_button).to_be_visible(timeout=10_000)
    expect(preview_button).to_be_enabled(timeout=10_000)
    expect(templates_button).to_be_visible(timeout=10_000)
    expect(templates_button).to_be_enabled(timeout=10_000)

    assert not failures, f"5xx при safe toolbar smoke: {failures}"
    critical = _filter_editor_errors(console)
    assert not critical, f"Неотфильтрованные console.error в safe toolbar smoke: {critical}"


@allure.feature("Authed UI")
@allure.story("UI-004c: клик по первой карточке на дашборде ведёт в edit_pres")
def test_dashboard_card_click_opens_editor(authed_page: Page, ui_base_url):
    authed_page.goto(f"{ui_base_url}/dashboard/presentations")
    authed_page.wait_for_load_state("networkidle", timeout=20_000)

    first_card = authed_page.locator("a[href*='/dashboard/edit_pres']").first
    expect(first_card).to_be_visible(timeout=10_000)
    href = first_card.get_attribute("href") or ""
    assert EDITOR_CARD_HREF_RE.search(href), f"href не содержит editor URL с presentation_id: {href!r}"

    first_card.click()
    authed_page.wait_for_url(lambda u: "/dashboard/edit_pres" in u, timeout=15_000)
    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
