"""Регрессионный guard табличной verbatim-генерации редактора.

Provenance задачи — Bitrix 28836 / MR 675 (hotfix/t_28836-table-smart-source,
смерджен в stage). Имя селектора task-neutral по правилу test governance.

QA black-box проверка на границе продукта (редактор + backend), не юнит-тест.
Генерирует слайд с таблицей из промпта и проверяет, что данные источника
сохранены (нет потери фактов) при разном числе строк, и что нет 5xx.

Сценарий создаёт СВЕЖУЮ одноразовую презентацию и проверяет реальную DOM-таблицу
(`table_container`), а не `#editorLayer.innerText` (он содержит эхо промпта из
AI-панели и видимый слайд) и не blob презентации (может содержать предсуществующие
данные). Мутация gated флагом QA_ALLOW_TABLE_GENERATION_MUTATION=true.
"""

import os
import re
import time

import allure
import pytest
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, expect

from tests.ui.editor_content_helpers import (
    assert_editor_health,
    create_disposable_presentation,
    delete_presentation,
    open_editor,
)
from tests.ui.editor_tables_helpers import read_editor_tables_state

# Пары (промпт, обязательные факты). Границы: таблица малой и большей размерности.
TABLE_CASES = [
    pytest.param(
        "яблоки 10 кг цена за килограмм 150 рублей; "
        "груша 30 килограм, цена за килограмм 200 рублей",
        ("яблок", "150", "груш", "200"),
        id="two-rows",
    ),
    pytest.param(
        "банан 12 кг цена за килограмм 90 рублей; "
        "киви 25 килограм, цена за килограмм 210 рублей; "
        "апельсин 40 килограм, цена за килограмм 130 рублей; "
        "слива 15 килограм, цена за килограмм 175 рублей",
        ("банан", "90", "киви", "210", "апельсин", "130", "слива", "175"),
        id="four-rows",
    ),
]


def _watch(page: Page) -> tuple[list[str], list[str]]:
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


def _dismiss_blocking_overlays(page: Page) -> None:
    """Закрыть блокирующие модалки/поповеры (напр. модалка ошибки стенда)."""
    for _ in range(5):
        overlay = page.locator("[class*='popover_wrapper']").first
        if overlay.count() == 0 or not overlay.is_visible():
            return
        close = page.locator("[class*='button_close_box'] button").first
        if close.count() and close.is_visible():
            close.click()
        else:
            page.keyboard.press("Escape")
        page.wait_for_timeout(500)


def _generate_table_slide(page: Page, prompt: str) -> None:
    ai = page.locator('button#guide-create-presentation[data-modal-type="ai"]')
    expect(ai).to_be_visible(timeout=15_000)
    for _ in range(5):
        try:
            ai.click(trial=True, timeout=2_000)
            break
        except PlaywrightTimeoutError:
            _dismiss_blocking_overlays(page)
    ai.click()

    menu = page.locator("#choose_file_type")
    expect(menu).to_be_visible(timeout=10_000)
    menu.get_by_text("Слайд", exact=True).click()

    prompt_box = page.locator("textarea#editContent")
    expect(prompt_box).to_be_visible(timeout=10_000)
    prompt_box.fill(f"создай таблицу с параметрами: {prompt}")

    submit = page.locator("#guide-create-presentation-btn")
    expect(submit).to_be_enabled(timeout=10_000)
    submit.click()


def _wait_for_generated_table(page: Page, expected_facts: tuple[str, ...], timeout_ms: int = 300_000) -> dict:
    """Ждём таблицу редактора, в ячейках которой присутствуют факты источника.

    Нельзя ждать просто появления первой таблицы: шаблон может содержать
    плейсхолдер-таблицу (Lorem Ipsum) ещё до генерации.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        state = read_editor_tables_state(page)
        for table in state["tables"]:
            flat = " ".join(cell["text"] for row in table["rowData"] for cell in row["cells"]).lower()
            if all(re.search(fact, flat) for fact in expected_facts):
                return table
        page.wait_for_timeout(1000)
    raise AssertionError(
        "Таблица с фактами источника не появилась после генерации: "
        f"{[[c['text'] for c in r['cells']] for t in state['tables'] for r in t['rowData']]}"
    )


@pytest.mark.ai
@allure.feature("Editor generation")
@allure.story("Verbatim table keeps source facts")
@pytest.mark.parametrize("prompt,expected_facts", TABLE_CASES)
def test_editor_table_verbatim_generation(
    authed_page: Page, ui_base_url, prompt, expected_facts,
    api_client, auth_token,
):
    if os.getenv("QA_ALLOW_TABLE_GENERATION_MUTATION", "").lower() != "true":
        pytest.skip(
            "QA_ALLOW_TABLE_GENERATION_MUTATION=true не задан: "
            "генерация добавляет слайд в презентацию"
        )

    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        failures, console = _watch(authed_page)
        open_editor(
            authed_page,
            f"{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}",
        )

        with allure.step("AI → Слайд → промпт с таблицей → генерация"):
            _generate_table_slide(authed_page, prompt)

        with allure.step("Таблица появилась и данные источника сохранены"):
            table = _wait_for_generated_table(authed_page, expected_facts)
            matrix = [[cell["text"] for cell in row["cells"]] for row in table["rowData"]]
            flat = " ".join(" ".join(row) for row in matrix).lower()
            for fact in expected_facts:
                assert re.search(fact, flat), f"потерян факт {fact!r}; матрица={matrix}"

        with allure.step("Нет 5xx и console.error во время генерации"):
            assert_editor_health(authed_page, failures, console)
    finally:
        delete_presentation(api_client, auth_token, presentation_id, raise_on_failure=False)
