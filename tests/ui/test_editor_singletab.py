"""UI-011 / UI-012 — copy/paste и группировка ВНУТРИ ОДНОЙ ВКЛАДКИ редактора.

Контекст:
- BUG-004 крашит редактор при cross-tab paste СГРУППИРОВАННЫХ элементов
  (см. tests/ui/test_bug004_crosstab.py:UI-005).
- Single-tab сценарии должны работать всегда. Если падают — это новый баг.

Что покрываем:
- UI-011 single-tab Ctrl+A→Ctrl+C→Ctrl+V — редактор не белеет, нет 5xx,
  нет неотфильтрованных console.error.
- UI-012 single-tab Ctrl+A→Ctrl+G — группировка не крашит, нет 5xx,
  нет неотфильтрованных console.error.

Без data-testid от фронта более точный assert (например, «появилась группа
с N элементами в DOM») — нестабилен. Поэтому assert-набор baseline:
структура редактора жива + сетевые/консольные сигналы чистые.
"""

import allure
from playwright.sync_api import Page, expect

from tests.ui.helpers.editor_entry import open_presentation

# Известные «шумные» строки от SPA-редактора, которые не баг.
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
)


def _filter_critical(errors: list[str]) -> list[str]:
    return [e for e in errors if not any(p in e for p in EDITOR_NOISE)]


def _focus_and_select_all(page: Page) -> None:
    """Ставит фокус в редактор и выделяет всё: общая прелюдия single-tab сценариев."""
    # Кликаем по самому редактору, а не по body (на body может лежать canvas-overlay).
    page.locator("[class*='editor']").first.click()
    page.keyboard.press("Control+A")
    page.wait_for_timeout(300)


def _assert_editor_survived(
    page: Page, failures: list[str], console: list[str], action: str
) -> None:
    """Проверяет, что редактор не белеет и не оставил критичных ошибок после действия."""
    # Главный признак «не белый экран»: редактор всё ещё смонтирован.
    expect(page.locator("[class*='editor']").first).to_be_visible(timeout=5_000)
    assert not failures, f"5xx после {action}: {failures}"
    critical = _filter_critical(console)
    assert not critical, f"Неотфильтрованные console.error после {action}: {critical}"


@allure.feature("Editor (single-tab)")
@allure.story("UI-011: Ctrl+A→Ctrl+C→Ctrl+V в одной вкладке — редактор не белеет")
def test_singletab_copy_paste_does_not_crash(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = open_presentation(
        authed_page, ui_base_url, ui_presentation_id, settle_ms=2_000
    )

    _focus_and_select_all(authed_page)
    authed_page.keyboard.press("Control+C")
    authed_page.wait_for_timeout(300)
    authed_page.keyboard.press("Control+V")
    authed_page.wait_for_timeout(2_000)

    _assert_editor_survived(authed_page, failures, console, "single-tab paste")


@allure.feature("Editor (single-tab)")
@allure.story("UI-012: Ctrl+A→Ctrl+G в одной вкладке — группировка не крашит редактор")
def test_singletab_group_does_not_crash(authed_page: Page, ui_base_url, ui_presentation_id):
    failures, console = open_presentation(
        authed_page, ui_base_url, ui_presentation_id, settle_ms=2_000
    )

    _focus_and_select_all(authed_page)
    authed_page.keyboard.press("Control+G")
    authed_page.wait_for_timeout(2_000)

    # Группировка не должна крашить редактор (BUG-004 — это про cross-tab paste
    # сгруппированных, а сама группировка в одной вкладке должна работать).
    _assert_editor_survived(authed_page, failures, console, "single-tab Ctrl+G")


@allure.feature("Editor (single-tab)")
@allure.story("UI-012b: Ctrl+A→Ctrl+G→Ctrl+C→Ctrl+V в той же вкладке — комбо не крашит")
def test_singletab_group_then_copy_paste_does_not_crash(
    authed_page: Page, ui_base_url, ui_presentation_id
):
    """Комбинированный single-tab сценарий: группируем и тут же копируем-вставляем
    в той же вкладке. Это НЕ репро BUG-004 (BUG-004 — cross-tab), но проверяет,
    что в пределах одной вкладки полный пайплайн работает.
    """
    failures, console = open_presentation(
        authed_page, ui_base_url, ui_presentation_id, settle_ms=2_000
    )

    _focus_and_select_all(authed_page)
    authed_page.keyboard.press("Control+G")
    authed_page.wait_for_timeout(500)
    authed_page.keyboard.press("Control+C")
    authed_page.wait_for_timeout(300)
    authed_page.keyboard.press("Control+V")
    authed_page.wait_for_timeout(2_000)

    _assert_editor_survived(authed_page, failures, console, "group→copy→paste в одной вкладке")
