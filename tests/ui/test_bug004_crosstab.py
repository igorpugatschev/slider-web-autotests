"""UI-005: BUG-004 — cross-tab copy/paste между двумя вкладками редактора.

Контекст бага (.reports/bug-reports/BUG-004_*.md):
- Симптом: белый экран при вставке СГРУППИРОВАННЫХ элементов из другой вкладки.
- Корневая причина: pasteSomeItem() ломает parentId у msoGroup.
- Воспроизведение: Ctrl+G → Ctrl+C во вкладке B → Ctrl+V во вкладке A.

Что покрываем здесь автоматически:
1. UI-005a — две вкладки одной презентации стабильно открываются (baseline стабильности).
2. UI-005b — наивный cross-tab Ctrl+A→Ctrl+C→Ctrl+V БЕЗ группировки;
   ожидаем, что редактор не белеет (5xx нет, [class*='editor'] остаётся в DOM).
3. UI-005c — полный репро (с Ctrl+G) skipped: требует canvas-specific
   взаимодействия с React-редактором (выделение конкретных элементов рамкой,
   меню группировки), что нестабильно через Playwright без data-testid.
   Полный репро — в ручных TC-CP-001..006.
"""

import allure
import pytest
from playwright.sync_api import BrowserContext, Page, expect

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


def _editor_url(base: str, pid: int) -> str:
    return f"{base}/dashboard/edit_pres?presentation_id={pid}"


def _goto_editor(page: Page, url: str):
    response = page.goto(url)
    assert response is not None and response.status == 200
    return response


@allure.feature("Editor (BUG-004)")
@allure.story("UI-005a: две вкладки одной презентации стабильно загружаются")
def test_two_tabs_same_presentation_stable(
    authed_context: BrowserContext, ui_base_url, ui_presentation_id
):
    p1 = authed_context.new_page()
    p2 = authed_context.new_page()
    fail1: list[str] = []
    fail2: list[str] = []
    console1: list[str] = []
    console2: list[str] = []
    p1.on("response", lambda r: fail1.append(f"{r.status} {r.url}") if r.status >= 500 else None)
    p2.on("response", lambda r: fail2.append(f"{r.status} {r.url}") if r.status >= 500 else None)
    p1.on("console", lambda m: console1.append(m.text) if m.type == "error" else None)
    p2.on("console", lambda m: console2.append(m.text) if m.type == "error" else None)

    _goto_editor(p1, _editor_url(ui_base_url, ui_presentation_id))
    _goto_editor(p2, _editor_url(ui_base_url, ui_presentation_id))

    expect(p1.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
    expect(p2.locator("[class*='editor']").first).to_be_visible(timeout=20_000)

    assert not fail1, f"5xx в tab1: {fail1}"
    assert not fail2, f"5xx в tab2: {fail2}"
    critical1 = _filter_critical(console1)
    critical2 = _filter_critical(console2)
    assert not critical1, f"Неотфильтрованные console.error в tab1: {critical1}"
    assert not critical2, f"Неотфильтрованные console.error в tab2: {critical2}"


@allure.feature("Editor (BUG-004)")
@allure.story("UI-005b: cross-tab Ctrl+A/C/V БЕЗ Ctrl+G — редактор не белеет")
def test_crosstab_paste_without_grouping_does_not_crash(
    authed_context: BrowserContext, ui_base_url, ui_presentation_id
):
    src = authed_context.new_page()
    dst = authed_context.new_page()
    src_5xx: list[str] = []
    dst_5xx: list[str] = []
    src_console: list[str] = []
    dst_console: list[str] = []
    src.on("response", lambda r: src_5xx.append(f"{r.status} {r.url}") if r.status >= 500 else None)
    dst.on("response", lambda r: dst_5xx.append(f"{r.status} {r.url}") if r.status >= 500 else None)
    src.on("console", lambda m: src_console.append(m.text) if m.type == "error" else None)
    dst.on("console", lambda m: dst_console.append(m.text) if m.type == "error" else None)

    _goto_editor(src, _editor_url(ui_base_url, ui_presentation_id))
    _goto_editor(dst, _editor_url(ui_base_url, ui_presentation_id))
    expect(src.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
    expect(dst.locator("[class*='editor']").first).to_be_visible(timeout=20_000)

    # Дать редактору домонтироваться (canvas/svg, обработчики клавиатуры).
    src.wait_for_timeout(2_000)
    dst.wait_for_timeout(2_000)

    # Кликаем по самому редактору, а не по body: на body может лежать overlay
    # (canvas/portal), из-за которого Playwright считает body «not visible».
    src.bring_to_front()
    src.locator("[class*='editor']").first.click()
    src.keyboard.press("Control+A")
    src.keyboard.press("Control+C")

    dst.bring_to_front()
    dst.locator("[class*='editor']").first.click()
    dst.keyboard.press("Control+V")
    dst.wait_for_timeout(2_000)

    # Главный assert «не белый экран»: редактор всё ещё смонтирован.
    expect(dst.locator("[class*='editor']").first).to_be_visible(timeout=5_000)
    assert not src_5xx, f"5xx в tab1: {src_5xx}"
    assert not dst_5xx, f"5xx в tab2: {dst_5xx}"
    src_critical = _filter_critical(src_console)
    dst_critical = _filter_critical(dst_console)
    assert not src_critical, f"Неотфильтрованные console.error в tab1: {src_critical}"
    assert not dst_critical, f"Неотфильтрованные console.error в tab2: {dst_critical}"


@allure.feature("Editor (BUG-004)")
@allure.story("UI-005c: полный репро BUG-004 (Ctrl+G→Ctrl+C→Ctrl+V) — manual only")
@pytest.mark.skip(
    reason=(
        "BUG-004 краш появляется только при копировании СГРУППИРОВАННЫХ элементов "
        "(Ctrl+G→Ctrl+C во вкладке B→Ctrl+V во вкладке A). Программный репро через "
        "Playwright требует canvas-specific взаимодействия с React-редактором "
        "(выделение элементов рамкой, контекстное меню «Сгруппировать»), что нестабильно "
        "без data-testid от фронта. Полный репро — в .reports/bug-reports/"
        "BUG-004_test_cases.md (TC-CP-001..006). После добавления data-testid в редактор — "
        "снять skip и реализовать."
    )
)
def test_crosstab_paste_grouped_white_screen(
    authed_context: BrowserContext, ui_base_url, ui_presentation_id
):
    pass
