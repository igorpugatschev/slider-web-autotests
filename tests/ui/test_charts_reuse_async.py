"""Первая волна Charts → Python. Collection и самопроверки не означают product PASS."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from playwright.async_api import async_playwright

from tests.ui.editor_content_helpers import (
    create_disposable_presentation, delete_presentation, get_presentation_json,
)
from tests.ui.charts_reuse_async import (
    ChartTableFillNotPersisted, ChartTableFillUndoNotApplied, chart_value_case, label_edit_case,
    table_compression_case, table_fill_toggle_case,
    table_fill_undo_redo_case, transpose_case,
)
from tests.ui.charts_data_reuse_async import (
    clear_numeric_cell_case, column_insert_delete_case, long_label_case,
    row_insert_delete_case, total_row_toggle_case, transpose_chart_case,
)
from tests.ui.charts_creation_reuse_async import (
    cancel_bar_creation_case, create_bar_direction_case,
)

CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "data/chart_reuse/data_cases.json").read_text()
)

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@pytest.fixture
def reuse_document(api_client, auth_token, tmp_path):
    title = f"qa-charts-{uuid4().hex[:16]}"
    ident = create_disposable_presentation(api_client, auth_token, title=title)
    receipt = {"presentation_id": ident, "title": title, "owner": "charts-python-reuse", "cleanup": "pending"}
    path = tmp_path / "fixture.json"
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    try:
        yield ident
    finally:
        result = delete_presentation(api_client, auth_token, ident, owner="charts-python-reuse")
        receipt["cleanup"] = result.status
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")


def run_async(coro):
    """Свежий event loop в отдельном потоке.

    Sync-фикстура авторизации использует playwright sync browser и оставляет
    запущенный loop в потоке воркера; asyncio.run() в том же потоке падает.
    """
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


def _run_edit_case(brand, state, context_args, ui_base_url, ident, api_client,
                   auth_token, case, tmp_path):
    """Общий публичный вызов для сценариев редактирования в editor."""
    return run_async(run_case(
        brand, state, context_args,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={ident}",
        ident, api_client, auth_token, case, tmp_path,
    ))


def executable(brand: str) -> str:
    # Текущее окно: только Chrome. Яндекс не запускается до отдельного указания.
    if brand != "chrome":
        pytest.skip(f"{brand}: вне текущего browser scope; это NOT_RUN")
    candidates = [os.getenv("QA_BROWSER_CHROME_EXECUTABLE")]
    candidates += [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "google-chrome", "google-chrome-stable",
    ]
    for candidate in filter(None, candidates):
        if Path(candidate).is_file():
            return candidate
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    pytest.skip(f"{brand}: задайте QA_BROWSER_{brand.upper()}_EXECUTABLE; это NOT_RUN")


async def run_case(brand, state, context_args, url, ident, api_client, auth_token, value, artifact_dir):
    executable_path = executable(brand)
    started_utc = utc_now()
    script_paths: set[str] = set()
    observations: dict = {}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=executable_path, headless=True)
        try:
            context = await browser.new_context(**{**context_args, "storage_state": state})
            try:
                page = await context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda request: script_paths.add(urlsplit(request.url).path)
                        if request.resource_type == "script" else None)
                await context.tracing.start(screenshots=True, snapshots=True, sources=True)

                async def read_snapshot():
                    # Синхронный сетевой helper — вне event loop. Браузерные объекты не передаются потокам.
                    return await asyncio.to_thread(get_presentation_json, api_client, auth_token, ident)

                try:
                    if value == "readiness":
                        response = await page.goto(url, wait_until="domcontentloaded")
                        assert response and response.status == 200
                        await page.locator("#initial-loader").wait_for(state="hidden")
                        await page.get_by_role("button").filter(has_text="Импорт презентации").last.wait_for(state="visible")
                    elif value is None:
                        await table_compression_case(page, url, read_snapshot)
                    elif value == "table_fill_toggle":
                        await table_fill_toggle_case(page, url, read_snapshot)
                    elif value == "table_fill_undo_redo":
                        await table_fill_undo_redo_case(page, url, read_snapshot)
                    elif value == "label_edit":
                        await label_edit_case(page, url, read_snapshot)
                    elif value == "transpose":
                        await transpose_case(page, url, read_snapshot)
                    elif value == "data_row_structure":
                        await row_insert_delete_case(page, url, read_snapshot)
                    elif value == "data_column_structure":
                        await column_insert_delete_case(page, url, read_snapshot, observations)
                    elif value == "data_total_row":
                        await total_row_toggle_case(page, url, read_snapshot, observations)
                    elif value == "data_long_label":
                        await long_label_case(page, url, read_snapshot, observations)
                    elif value == "data_clear_cell":
                        await clear_numeric_cell_case(page, url, read_snapshot, observations)
                    elif value == "data_transpose_chart":
                        await transpose_chart_case(page, url, read_snapshot, observations)
                    elif isinstance(value, str) and value.startswith("creation_dir_"):
                        button_index = int(value.rsplit("_", 1)[1])
                        await create_bar_direction_case(page, url, read_snapshot, button_index)
                    elif value == "creation_cancel":
                        await cancel_bar_creation_case(page, url, read_snapshot)
                    else:
                        await chart_value_case(page, url, read_snapshot, value)
                    assert not errors, f"Ошибки страницы: {errors}"
                finally:
                    evidence = {
                        "case": str(value),
                        "captured_at_utc": started_utc,
                        "finished_at_utc": utc_now(),
                        "browser_version": browser.version,
                        "editor_script_asset_paths": sorted(
                            path for path in script_paths if "editor" in path.lower()
                        ),
                        "all_script_asset_paths": sorted(script_paths),
                        "presentation_id": ident,
                        "sha_binding": "GAP: точные Git SHA стенда неизвестны",
                        "case_observation": observations,
                    }
                    evidence_path = artifact_dir / "runtime-evidence.json"
                    evidence_path.write_text(
                        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
                    )
                    await context.tracing.stop(path=artifact_dir / "trace.zip")
            finally:
                await context.close()
        finally:
            await browser.close()


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_chart_reuse_single_cell_edit_and_reopen(
    browser_brand, case, auth_storage_state, browser_context_args,
    ui_base_url, reuse_document, api_client, auth_token, tmp_path,
):
    # Совместимый entrypoint pytest; сценарий целиком async. Независимые nodes — xdist.
    run_async(run_case(
        browser_brand, auth_storage_state, browser_context_args,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={reuse_document}",
        reuse_document, api_client, auth_token, case["value"], tmp_path,
    ))


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_table_reuse_compression_and_reopen(
    browser_brand, auth_storage_state, browser_context_args,
    ui_base_url, reuse_document, api_client, auth_token, tmp_path,
):
    run_async(run_case(
        browser_brand, auth_storage_state, browser_context_args,
        f"{ui_base_url}/dashboard/edit_pres?presentation_id={reuse_document}",
        reuse_document, api_client, auth_token, None, tmp_path,
    ))


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_reuse_readonly_readiness(browser_brand, auth_storage_state, browser_context_args, ui_base_url, tmp_path):
    run_async(run_case(browser_brand, auth_storage_state, browser_context_args,
                         f"{ui_base_url}/dashboard/presentations", None, None, None, "readiness", tmp_path))


@pytest.fixture
def edit_case_runner(
    browser_brand, auth_storage_state, browser_context_args,
    ui_base_url, reuse_document, api_client, auth_token, tmp_path,
):
    """Захватить общий UI/API контекст и вернуть вызов одного edit-case."""
    def run(case: str):
        return _run_edit_case(
            browser_brand, auth_storage_state, browser_context_args, ui_base_url,
            reuse_document, api_client, auth_token, case, tmp_path,
        )
    return run


@pytest.mark.ui
@pytest.mark.xfail(
    strict=True, raises=ChartTableFillNotPersisted,
    reason="BUG-CHART-TABLE-FILL-PERSISTENCE — docs/known-issues/chart-table-fill-persistence.md",
)
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_reuse_table_fill_toggle_and_reopen(edit_case_runner):
    """TableFillToggle off/on в диаграммной таблице + независимый theme oracle."""
    edit_case_runner("table_fill_toggle")


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_reuse_label_edit_and_reopen(edit_case_runner):
    """Переименовать ряд и категорию через Data-grid, сохранить/reopen, доказать ровно 2 изменения."""
    edit_case_runner("label_edit")


@pytest.mark.ui
@pytest.mark.xfail(
    strict=True, raises=ChartTableFillUndoNotApplied,
    reason="BUG-CHART-TABLE-FILL-UNDO — docs/known-issues/chart-table-fill-undo.md",
)
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_reuse_table_fill_undo_redo(edit_case_runner):
    """Штатные Undo/Redo переключателя; persistence проверяется отдельно."""
    edit_case_runner("table_fill_undo_redo")


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_reuse_transpose_and_restore(edit_case_runner):
    """Транспонировать данные ('Транспонировать данные'), затем обратно, с save/reopen."""
    edit_case_runner("transpose")


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_data_row_insert_delete(edit_case_runner):
    """Штатная вставка и удаление ряда данных с save/reopen и возвратом baseline."""
    edit_case_runner("data_row_structure")


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_data_column_insert_delete(edit_case_runner):
    """Штатная вставка и удаление категории с save/reopen и сохранением исходных данных."""
    edit_case_runner("data_column_structure")


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_data_total_row_toggle(edit_case_runner):
    """Показать/скрыть строку 100% через UI и подтвердить serialize/reopen флага."""
    edit_case_runner("data_total_row")


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_data_long_label(edit_case_runner):
    """Длинная подпись категории через UI: точное сохранение строки и соседних данных."""
    edit_case_runner("data_long_label")


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_data_clear_numeric_cell(edit_case_runner):
    """Очистка числовой ячейки: пустота/ноль/строка различаются typed gap без product FAIL."""
    edit_case_runner("data_clear_cell")


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_data_transpose_chart(edit_case_runner):
    """'Транспонировать диаграмму': меняются роли series/categories при прежней UI-матрице."""
    edit_case_runner("data_transpose_chart")


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
@pytest.mark.parametrize(
    "button_index,case_value",
    [(0, "creation_dir_0"), (1, "creation_dir_1"),
     (2, "creation_dir_2"), (3, "creation_dir_3")],
    ids=["up", "left", "right", "down"],
)
def test_charts_creation_direction(edit_case_runner, button_index, case_value):
    """Создать bar кнопкой направления, сохранить/reopen, доказать direction в модели."""
    edit_case_runner(case_value)


@pytest.mark.ui
@pytest.mark.parametrize("browser_brand", ["chrome"])
def test_charts_creation_cancel(edit_case_runner):
    """Outside-close поповера не создаёт диаграмму (API до и после, без Esc)."""
    edit_case_runner("creation_cancel")
