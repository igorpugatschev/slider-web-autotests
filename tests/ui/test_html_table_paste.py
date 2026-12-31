"""UI-013: вставка HTML-таблицы в редактор Slider AI.

Сценарий:
1. Открыть редактор.
2. Положить HTML с <table> в системный буфер обмена через clipboard API
   (chromium-only: requires clipboard-write permission, выдан в conftest).
3. Кликнуть в редактор → Ctrl+V.
4. Проверить native table shape 3×3 и точные literal-значения.
5. Проверить, что редактор не падает, не даёт 5xx и console.error.
"""

import allure
from playwright.sync_api import Page, expect

from tests.ui.editor_tables_helpers import read_table_text_matrix, wait_for_editor_table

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

# Простая таблица 3×3 — text/html и text/plain версии для совместимости.
SAMPLE_TABLE_HTML = """
<table border="1">
  <tr><th>Колонка 1</th><th>Колонка 2</th><th>Колонка 3</th></tr>
  <tr><td>A1</td><td>B1</td><td>C1</td></tr>
  <tr><td>A2</td><td>B2</td><td>C2</td></tr>
</table>
""".strip()

SAMPLE_TABLE_PLAIN = "Колонка 1\tКолонка 2\tКолонка 3\nA1\tB1\tC1\nA2\tB2\tC2"


def _filter_critical(errors: list[str]) -> list[str]:
    return [e for e in errors if not any(p in e for p in EDITOR_NOISE)]


def _editor_url(base: str, pid: int) -> str:
    return f"{base}/dashboard/edit_pres?presentation_id={pid}"


@allure.feature("Editor (clipboard)")
@allure.story("UI-013: внешняя HTML-таблица вставляется как native table с literal-значениями")
def test_paste_html_table_into_editor(authed_page: Page, ui_base_url, ui_presentation_id):
    failures: list[str] = []
    console: list[str] = []
    authed_page.on(
        "response",
        lambda r: failures.append(f"{r.status} {r.url}") if r.status >= 500 else None,
    )
    authed_page.on(
        "console",
        lambda m: console.append(m.text) if m.type == "error" else None,
    )

    response = authed_page.goto(_editor_url(ui_base_url, ui_presentation_id))
    assert response is not None and response.status == 200
    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=20_000)
    authed_page.wait_for_timeout(2_000)

    # Положить HTML+plain в буфер обмена через async clipboard API.
    # Требует clipboard-write permission (выдан в conftest для chromium).
    authed_page.evaluate(
        """
        async ({ html, plain }) => {
            const item = new ClipboardItem({
                "text/html": new Blob([html], { type: "text/html" }),
                "text/plain": new Blob([plain], { type: "text/plain" }),
            });
            await navigator.clipboard.write([item]);
        }
        """,
        {"html": SAMPLE_TABLE_HTML, "plain": SAMPLE_TABLE_PLAIN},
    )

    # Кликаем по редактору (на body — overlay из canvas, click может зафейлиться).
    authed_page.locator("[class*='editor']").first.click()
    authed_page.keyboard.press("ControlOrMeta+V")
    wait_for_editor_table(authed_page, rows=3, columns=3, timeout=15_000)
    assert read_table_text_matrix(authed_page) == [
        ["Колонка 1", "Колонка 2", "Колонка 3"],
        ["A1", "B1", "C1"],
        ["A2", "B2", "C2"],
    ]

    # Health oracle дополняет, но не заменяет проверку созданной таблицы и данных.
    expect(authed_page.locator("[class*='editor']").first).to_be_visible(timeout=5_000)

    assert not failures, f"5xx после вставки HTML-таблицы: {failures}"
    critical = _filter_critical(console)
    assert not critical, f"Неотфильтрованные console.error после вставки таблицы: {critical}"
