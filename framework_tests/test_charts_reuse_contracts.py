"""Проверки независимого oracle и асинхронного ожидания; продукт не запускается."""
from copy import deepcopy
import asyncio
import json
from pathlib import Path

import pytest

from tests.ui.test_charts_reuse_async import run_async
from utils.charts_reuse_contracts import (
    assert_bar_data_preserved, assert_data_layout, assert_dom_spreadsheet,
    assert_label_edit, assert_only_table_fill_changed, assert_single_value_edit,
    assert_table_fill_state, assert_undo_restores_baseline, bar_sheet_matrix,
    chart_data, chart_items, chart_theme_from_table, table_fill_matches,
    table_text_matrix, transpose_matrix,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def before():
    return {"dataLabels": ["A", "B"], "datasets": [
        {"label": "План", "values": [10, -5]}, {"label": "Факт", "values": [12, 8]},
    ]}


def test_async_contract_with_active_sync_playwright_loop(page) -> None:
    """Sync Playwright page fixture оставляет loop в потоке; run_async работает в другом."""
    from tests.ui.charts_reuse_async import persisted

    page.set_content("<main id='root'></main>")

    async def read():
        return {"ready": True}

    assert run_async(persisted(read, lambda payload: payload["ready"])) == {"ready": True}


@pytest.mark.parametrize("value", [17, 0, -5, 0.000001, 1000000000])
def test_single_value_oracle_accepts_only_requested_edit(before, value):
    after = deepcopy(before)
    after["datasets"][0]["values"][0] = value
    assert_single_value_edit(before, after, value)
    assert before["datasets"][0]["values"][0] == 10


@pytest.mark.parametrize("defect", ["other-cell", "other-series", "missing-series", "categories", "series-name", "no-edit"])
def test_single_value_oracle_rejects_data_loss(before, defect):
    after = deepcopy(before)
    after["datasets"][0]["values"][0] = 17
    if defect == "other-cell":
        after["datasets"][0]["values"][1] = 999
    elif defect == "other-series":
        after["datasets"][1]["values"][0] = 999
    elif defect == "missing-series":
        after["datasets"].pop()
    elif defect == "categories":
        after["dataLabels"].reverse()
    elif defect == "series-name":
        after["datasets"][1]["label"] = "Чужой"
    else:
        after["datasets"][0]["values"][0] = 10
    with pytest.raises(AssertionError):
        assert_single_value_edit(before, after, 17)


def test_table_oracle_reads_ui_text_templates_without_losing_zero():
    item = {"chartData": {"data": {"values": [[
        {"value": {"v": 0}},
        {"value": {"v": 17, "m": "17,00"}},
        {"value": {"v": 8}, "customFormat": {"label": {"templates": [
            {"before": "Текст", "hideValue": True, "after": "!"},
        ]}}},
    ]]}}}
    assert table_text_matrix(item) == [["0", "17,00", "Текст!"]]


def test_assert_label_edit_allows_only_two_named_changes(before):
    after = deepcopy(before)
    after["datasets"][0]["label"] = "Продажи"
    after["dataLabels"][0] = "Февраль"
    assert_label_edit(
        before, after, dataset_index=0, category_index=0,
        new_dataset_label="Продажи", new_category_label="Февраль",
    )
    after["datasets"][1]["values"][0] = 999
    with pytest.raises(AssertionError):
        assert_label_edit(
            before, after, dataset_index=0, category_index=0,
            new_dataset_label="Продажи", new_category_label="Февраль",
        )


def test_chart_reader_separates_standalone_table_from_data_table(before):
    chart = {"id": 1, "type": "chart", "chartType": "bar", "chartData": json.dumps(before)}
    table = {"id": 2, "type": "chart", "chartType": "table", "chartData": {}}
    assert chart_items({"slides": [{"items": [chart, table]}]}, "bar") == [chart]
    assert chart_data(chart) == before


@pytest.fixture
def table_fill_content():
    return {"contexts": {"theme": {"colorScheme": {"defaults": {
        "solid": {"colors": [{"fromTable": True}, {"fromTable": True}]},
        "gradient": {"colors": [{"fromTable": True}]},
    }}}}}


@pytest.mark.parametrize("expected", [True, False])
def test_table_fill_oracle_reads_both_modes_and_rejects_loss(table_fill_content, expected):
    content = deepcopy(table_fill_content)
    for mode in ("solid", "gradient"):
        for color in content["contexts"]["theme"]["colorScheme"]["defaults"][mode]["colors"]:
            color["fromTable"] = expected
    item = {"chartData": json.dumps(content)}
    assert chart_theme_from_table(item) == {"solid": [expected, expected], "gradient": [expected]}
    assert table_fill_matches(item, expected)
    assert not table_fill_matches(item, not expected)
    assert_table_fill_state(item, expected)
    before = chart_data(item)  # полное состояние ДО переключения

    heterogeneous = deepcopy(content)
    heterogeneous["contexts"]["theme"]["colorScheme"]["defaults"]["solid"]["colors"][1]["fromTable"] = not expected
    with pytest.raises(AssertionError):
        assert_table_fill_state({"chartData": heterogeneous}, expected)

    missing_mode = deepcopy(content)
    del missing_mode["contexts"]["theme"]["colorScheme"]["defaults"]["gradient"]
    with pytest.raises(AssertionError):
        assert_table_fill_state({"chartData": missing_mode}, expected, before=before)

    missing_color = deepcopy(content)
    missing_color["contexts"]["theme"]["colorScheme"]["defaults"]["solid"]["colors"].pop()
    with pytest.raises(AssertionError):
        assert_table_fill_state({"chartData": missing_color}, expected, before=before)


def test_table_fill_oracle_requires_both_modes_not_only_solid():
    content = {"contexts": {"theme": {"colorScheme": {"defaults": {
        "solid": {"colors": [{"fromTable": True}]},
    }}}}}
    item = {"chartData": content}
    assert chart_theme_from_table(item) == {"solid": [True]}
    assert not table_fill_matches(item, True)
    with pytest.raises(AssertionError):
        assert_table_fill_state(item, True)


@pytest.mark.parametrize("corrupt", ["false", "true", 1, 0, "absent"])
def test_table_fill_oracle_rejects_non_boolean_and_missing_flags(corrupt):
    solid = {"value": "#fff"}
    if corrupt != "absent":
        solid["fromTable"] = corrupt
    content = {"contexts": {"theme": {"colorScheme": {"defaults": {
        "solid": {"colors": [solid]},
        "gradient": {"colors": [{"fromTable": True}]},
    }}}}}
    item = {"chartData": content}
    assert "solid" not in chart_theme_from_table(item), f"Принят нестрогий флаг {corrupt!r}"
    assert not table_fill_matches(item, True)
    with pytest.raises(AssertionError):
        assert_table_fill_state(item, True)


def test_table_text_matrix_keeps_falsy_zero_mask():
    item = {"chartData": {"data": {"values": [[
        {"value": {"v": 17, "m": 0}},
        {"value": {"v": "", "m": "0"}},
    ]]}}}
    assert table_text_matrix(item) == [["0", "0"]]


def _fill_content(flag):
    return {
        "dataLabels": ["A"],
        "datasets": [{"label": "S", "values": [1]}],
        "note": {"empty": []},  # пустая коллекция ВНЕ темы обязана сравниваться
        "contexts": {"theme": {"colorScheme": {"defaults": {
            "solid": {"colors": [{"fromTable": flag, "value": "#fff"}], "other": "x"},
            "gradient": {"colors": [{"fromTable": flag, "value": "#000"}]},
        }}}},
    }


def test_only_table_fill_changed_accepts_pure_flag_flip():
    before = _fill_content(False)
    after = deepcopy(before)
    for mode in ("solid", "gradient"):
        after["contexts"]["theme"]["colorScheme"]["defaults"][mode]["colors"][0]["fromTable"] = True
    assert_only_table_fill_changed(before, after, True)


@pytest.mark.parametrize("defect", [
    "palette", "data", "categories", "mode", "series-name",
    "mode-other-property", "outside-empty",
])
def test_only_table_fill_changed_rejects_collateral_damage(defect):
    before = _fill_content(False)
    after = deepcopy(before)
    defaults = after["contexts"]["theme"]["colorScheme"]["defaults"]
    for mode in ("solid", "gradient"):
        defaults[mode]["colors"][0]["fromTable"] = True
    if defect == "palette":
        defaults["solid"]["colors"][0]["value"] = "#111"
    elif defect == "data":
        after["datasets"][0]["values"][0] = 2
    elif defect == "categories":
        after["dataLabels"] = ["B"]
    elif defect == "mode":
        del defaults["gradient"]
    elif defect == "mode-other-property":
        defaults["solid"]["other"] = "изменено"
    elif defect == "outside-empty":
        del after["note"]["empty"]
    else:
        after["datasets"][0]["label"] = "Чужой"
    with pytest.raises(AssertionError):
        assert_only_table_fill_changed(before, after, True)


def test_ui_assertion_signatures_match_installed_playwright_api():
    """Локальная проверка сигнатур UI API, а не только collection node-ов."""
    import ast
    import inspect
    from playwright.async_api import Locator, LocatorAssertions, Page

    source = (ROOT / "tests/ui/charts_reuse_async.py").read_text()
    checked = 0
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        for api in (LocatorAssertions, Locator, Page):
            method = getattr(api, node.func.attr, None)
            if not callable(method):
                continue
            params = inspect.signature(method).parameters
            for keyword in node.keywords:
                assert keyword.arg in params, (
                    f"{api.__name__}.{node.func.attr}: неизвестный аргумент {keyword.arg!r}"
                )
            checked += 1
            break
    assert checked >= 20, f"Проверено только {checked} вызовов UI API"


def test_table_fill_oracle_requires_persisted_theme():
    item = {"chartData": {"data": {"values": []}}}
    assert chart_theme_from_table(item) == {}
    assert not table_fill_matches(item, True)
    with pytest.raises(AssertionError):
        assert_table_fill_state(item, True)


def test_mapping_has_exact_catalog_and_live_python_references():
    import ast
    mapping = json.loads((ROOT / "data/chart_reuse/mapping.json").read_text())
    cases = mapping["cases"]
    assert len(cases) == 39 and len({c["source_id"] for c in cases}) == 39
    assert sum(c["source_id"].startswith("bar.") for c in cases) == 33
    assert sum(c["source_id"].startswith("table.") for c in cases) == 3
    assert sum(c["source_id"].startswith("chartfill.") for c in cases) == 3
    assert mapping["web_basis_sha"] == "38cb6ebf1548ff0fb30e6ee47858aa08ae667b04"
    for case in cases:
        assert case["runtime_status"] == "NOT_RUN"
        assert case["coverage"] in {"partial", "missing", "not_applicable", "needs_web_contract"}
        if case["source_id"].startswith("chartfill."):
            assert case["source_lines"] and case["oracle"], case["source_id"]
        for node in case["existing_nodes"]:
            filename, symbol = node.split("::")
            definitions = {n.name for n in ast.walk(ast.parse((ROOT / filename).read_text())) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            assert symbol in definitions, node


def test_cell_fill_gap_is_not_a_runnable_pytest_node():
    mapping = json.loads((ROOT / "data/chart_reuse/mapping.json").read_text())
    gap, = [c for c in mapping["cases"] if c["source_id"] == "chartfill.cell-fill.preparatory"]
    assert gap["coverage"] == "missing" and gap["runtime_status"] == "NOT_RUN"
    assert gap["existing_nodes"] == [] and gap["candidate_nodes"] == []
    assert "NOT_IMPLEMENTED" in gap["reason"]
    test_source = (ROOT / "tests/ui/test_charts_reuse_async.py").read_text()
    assert "test_charts_reuse_table_cell_fill_preparatory" not in test_source
    assert "QA_CHARTS_REUSE_CELL_FILL_RUNTIME" not in test_source


def test_independent_persisted_waits_progress_concurrently():
    from tests.ui.charts_reuse_async import persisted

    async def check():
        entered = 0
        both_entered = asyncio.Event()

        async def read():
            nonlocal entered
            entered += 1
            if entered == 2:
                both_entered.set()
            await both_entered.wait()
            return {"ready": True}

        result = await asyncio.wait_for(asyncio.gather(
            persisted(read, lambda p: p["ready"]),
            persisted(read, lambda p: p["ready"]),
        ), timeout=1)
        assert result == [{"ready": True}, {"ready": True}]

    run_async(check())


def test_persisted_timeout_does_not_become_pass():
    from tests.ui.charts_reuse_async import persisted

    async def read():
        return {"ready": False}

    with pytest.raises(AssertionError):
        run_async(persisted(read, lambda p: p["ready"], timeout=0))


@pytest.mark.parametrize("wrong", [False, "0", None])
def test_numeric_zero_is_not_boolean_text_or_missing(before, wrong):
    after = deepcopy(before)
    after["datasets"][0]["values"][0] = wrong
    with pytest.raises(AssertionError):
        assert_single_value_edit(before, after, 0)


def test_bar_sheet_matrix_uses_dataset_labels_not_data_values(before):
    item = {"chartData": deepcopy(before)}
    assert bar_sheet_matrix(item) == [
        ["", "A", "B"], ["План", "10", "-5"], ["Факт", "12", "8"],
    ]


def test_transpose_matrix_is_pure_math_and_roundtrips():
    matrix = [["", "A", "B"], ["План", "10", "-5"]]
    once = transpose_matrix(matrix)
    assert once == [["", "План"], ["A", "10"], ["B", "-5"]]
    assert transpose_matrix(once) == matrix


def test_assert_dom_spreadsheet_matches_expected_only():
    assert_dom_spreadsheet([["", "A"]], [["", "A"]])
    with pytest.raises(AssertionError):
        assert_dom_spreadsheet([["", "B"]], [["", "A"]])


def test_assert_bar_data_preserved_rejects_dataset_or_label_change(before):
    after = deepcopy(before)
    assert_bar_data_preserved(before, after)
    after["datasets"][0]["values"][0] = 999
    with pytest.raises(AssertionError):
        assert_bar_data_preserved(before, after)
    after = deepcopy(before)
    after["dataLabels"][0] = "Чужой"
    with pytest.raises(AssertionError):
        assert_bar_data_preserved(before, after)


def test_assert_bar_data_preserved_accepts_metadata_normalization(before):
    after = deepcopy(before)
    for series in after["datasets"]:
        series["formats"] = [None] * len(series["values"])
        series["initialColor"] = "#000000"
    after["annotations"] = {"axis": [{"id": "defaults_line_at"}]}
    assert_bar_data_preserved(before, after)


def test_assert_data_layout_toggle_and_roundtrip():
    before = {"chartData": {"contexts": {"data": {"layout": "DATASET_IN_ROW"}}}}
    after = {"chartData": {"contexts": {"data": {"layout": "DATASET_IN_COLUMN"}}}}
    assert_data_layout(before, after, changed=True)
    assert_data_layout(before, before, changed=False)
    with pytest.raises(AssertionError):
        assert_data_layout(before, after, changed=False)


def test_undo_requires_exact_baseline_and_rejects_removed_explicit_override():
    """Наследование допускается только при точном совпадении с исходным baseline."""
    before = _fill_content(False)
    assert_undo_restores_baseline(before, {"chartData": deepcopy(before)})

    inherited = deepcopy(before)
    del inherited["contexts"]["theme"]["colorScheme"]["defaults"]
    # Удаление уже существующего explicit override не проходит ни в helpers.
    with pytest.raises(AssertionError):
        assert_undo_restores_baseline(before, {"chartData": inherited})
    with pytest.raises(AssertionError):
        assert_only_table_fill_changed(before, inherited, False)

    corrupted = deepcopy(before)
    for mode in ("solid", "gradient"):
        corrupted["contexts"]["theme"]["colorScheme"]["defaults"][mode]["colors"][0]["fromTable"] = "false"
    with pytest.raises(AssertionError):
        assert_undo_restores_baseline(before, {"chartData": corrupted})

    # Исходный baseline без переключателя — другое допустимое наследуемое состояние.
    bare = deepcopy(inherited)
    assert_undo_restores_baseline(bare, {"chartData": deepcopy(bare)})


@pytest.mark.parametrize("theme,reopened,error_kind,expected", [
    ({}, False, "persistence", "known"),
    ({}, True, "persistence", "persistence"),
    ({"unexpected": True}, False, "persistence", "persistence"),
    ({}, False, "network", "network"),
])
def test_known_fill_xfail_requires_model_and_ui_confirmation(
    monkeypatch, theme, reopened, error_kind, expected,
):
    """XFAIL не маскирует неизвестный timeout, ошибку сети или другое UI-состояние."""
    from tests.ui import charts_reuse_async as helper

    item = {"id": "owned-chart", "type": "chart", "chartType": "bar",
            "chartData": {"contexts": {"theme": theme}}}
    snapshot = {"slides": [{"items": [item]}]}
    failure = helper.PersistedStateTimeout("контрольный timeout") if error_kind == "persistence" else OSError("контрольная сеть")

    async def no_op(*args, **kwargs):
        return None

    async def create(*args):
        return item

    class Toggle:
        click = no_op

    toggle = Toggle()
    async def get_toggle(*args):
        return toggle

    states = iter([False, reopened])
    async def read_ui(*args):
        return next(states)

    async def read_snapshot():
        return snapshot

    async def fail_save(*args):
        raise failure

    class Assertions:
        to_have_attribute = no_op
        to_have_text = no_op

    monkeypatch.setattr(helper, "open_editor", no_op)
    monkeypatch.setattr(helper, "create_bar", create)
    monkeypatch.setattr(helper, "open_chart_data_tab", no_op)
    monkeypatch.setattr(helper, "table_fill_toggle", get_toggle)
    monkeypatch.setattr(helper, "read_table_fill_ui", read_ui)
    monkeypatch.setattr(helper, "save_reopen", fail_save)
    monkeypatch.setattr(helper, "expect", lambda *args: Assertions())
    expected_type = {
        "known": helper.ChartTableFillNotPersisted,
        "persistence": helper.PersistedStateTimeout,
        "network": OSError,
    }[expected]
    with pytest.raises(expected_type) as result:
        run_async(helper.table_fill_toggle_case(None, "/unused-editor", read_snapshot))
    if expected == "known":
        assert result.value.__cause__ is failure
    else:
        assert result.value is failure



def test_delivered_dispatch_has_pending_cases_without_machine_specific_paths():
    """Возвращённые черновики должны быть доступны и не содержать путей одного ПК."""
    source = (ROOT / "tests/ui/test_charts_reuse_async.py").read_text()
    assert "transpose_case" in source
    assert "table_fill_undo_redo_case" in source
    assert "await transpose_case(page, url, read_snapshot)" in source
    assert "await table_fill_undo_redo_case(page, url, read_snapshot)" in source
    assert "/Volumes/" not in source and "EVIDENCE_DIR" not in source
    assert 'artifact_dir / "runtime-evidence.json"' in source
