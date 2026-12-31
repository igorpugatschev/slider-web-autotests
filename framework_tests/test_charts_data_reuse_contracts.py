"""Контрактные самопроверки oracle слота D (без браузера и продуктового runtime)."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from utils.charts_data_reuse_contracts import (
    CellClearOracleGap, assert_chart_transpose_semantics, assert_column_inserted,
    assert_long_label, assert_row_inserted, assert_semantic_equal,
    assert_total_row_hidden, assert_total_row_shown, classify_cleared_cell,
    insert_matrix_column, insert_matrix_row, layout_aware_sheet_matrix,
    replace_matrix_column, replace_matrix_row, semantic_projection,
    single_inserted_row, total_row_flag,
)
from utils.charts_reuse_contracts import chart_data_layout
from tests.ui.charts_data_reuse_async import (
    _set_payload_projection, _watch_console, _watch_document_requests,
)


ROOT = Path(__file__).resolve().parents[1]

BASE = {
    "dataLabels": ["Категория 1", "Категория 2"],
    "datasets": [
        {"label": "План", "values": [10, 20]},
        {"label": "Факт", "values": [12, 18]},
    ],
}


def _item(content: dict, *, layout: int = 0, total_row: bool = False) -> dict:
    data = deepcopy(content)
    data["contexts"] = {
        "data": {"layout": layout, "useTotalDataRow": total_row}
    }
    return {"chartData": data}


@pytest.fixture
def base() -> dict:
    return deepcopy(BASE)


def test_insert_matrix_row_preserves_original_rows(base):
    matrix = [["", "A", "B"], ["План", "10", "20"], ["Факт", "12", "18"]]
    result = insert_matrix_row(matrix, 2, ["", "", ""])
    assert result == [
        ["", "A", "B"], ["План", "10", "20"], ["", "", ""], ["Факт", "12", "18"],
    ]
    assert matrix[2] == ["Факт", "12", "18"], "Исходная матрица изменена"
    filled = replace_matrix_row(result, 2, ["Новый", "1", "2"])
    assert filled[2] == ["Новый", "1", "2"]


def test_insert_matrix_column_preserves_original_columns(base):
    matrix = [["", "A", "B"], ["План", "10", "20"], ["Факт", "12", "18"]]
    result = insert_matrix_column(matrix, 2, ["", "", ""])
    assert result == [
        ["", "A", "", "B"], ["План", "10", "", "20"], ["Факт", "12", "", "18"],
    ]
    assert matrix[0] == ["", "A", "B"], "Исходная матрица изменена"
    filled = replace_matrix_column(result, 2, ["C", "1", "2"])
    assert [row[2] for row in filled] == ["C", "1", "2"]


def test_row_insert_oracle_accepts_exact_row_and_rejects_loss(base):
    after = deepcopy(base)
    after["datasets"].insert(1, {"label": "Новый", "values": [7, 8]})
    assert_row_inserted(base, after, index=1, label="Новый", values=[7, 8])
    broken = deepcopy(after)
    broken["datasets"][0]["values"] = [99, 99]
    with pytest.raises(AssertionError):
        assert_row_inserted(base, broken, index=1, label="Новый", values=[7, 8])
    with pytest.raises(AssertionError):
        assert_row_inserted(base, after, index=1, label="Новый", values=[0, 0])


def test_column_insert_oracle_accepts_exact_category_and_rejects_loss(base):
    after = deepcopy(base)
    after["dataLabels"].insert(1, "Новая")
    for row in after["datasets"]:
        row["values"].insert(1, 5)
    assert_column_inserted(base, after, index=1, label="Новая", values=[5, 5])
    broken = deepcopy(after)
    broken["datasets"][1]["values"][0] = 99
    with pytest.raises(AssertionError):
        assert_column_inserted(base, broken, index=1, label="Новая", values=[5, 5])


def test_total_row_oracle_requires_one_extra_row_and_unchanged_model(base):
    before_item = _item(base)
    matrix = [["", "A", "B"], ["План", "10", "20"], ["Факт", "12", "18"]]
    shown_matrix = matrix + [["100%", "100%", "100%"]]
    shown_item = _item(base, total_row=True)
    extra = assert_total_row_shown(
        before_item, shown_item,
        baseline_matrix=matrix, shown_matrix=shown_matrix,
    )
    assert extra == ["100%", "100%", "100%"]
    assert_total_row_hidden(
        before_item, _item(base), baseline_matrix=matrix, hidden_matrix=matrix,
    )
    with pytest.raises(AssertionError):
        single_inserted_row(matrix, matrix + [["", "", ""], ["x", "y", "z"]])
    with pytest.raises(AssertionError):
        assert_total_row_hidden(
            before_item, _item(base, total_row=True),
            baseline_matrix=matrix, hidden_matrix=matrix,
        )


def test_long_label_oracle_requires_exact_value_and_preserves_numbers(base):
    value = "Длинная" * 50
    after = deepcopy(base)
    after["dataLabels"][0] = value
    assert_long_label(base, after, target="category", index=0, value=value)
    with pytest.raises(AssertionError):
        assert_long_label(base, after, target="category", index=0, value=value + "x")
    with pytest.raises(AssertionError):
        assert_long_label(base, after, target="dataset", index=0, value=value)


def test_total_row_flag_rejects_non_boolean_serialization(base):
    assert total_row_flag(_item(base)) is False
    assert total_row_flag(_item(base, total_row=True)) is True
    for invalid in ("false", "true", 0, 1, None):
        item = _item(base)
        item["chartData"]["contexts"]["data"]["useTotalDataRow"] = invalid
        with pytest.raises(AssertionError, match="useTotalDataRow ожидает bool"):
            total_row_flag(item)


def test_column_insert_oracle_rejects_wrong_test_data_length(base):
    after = deepcopy(base)
    after["dataLabels"].append("Новая")
    for row in after["datasets"]:
        row["values"].append(5)
    with pytest.raises(AssertionError, match="Тестовые данные столбца"):
        assert_column_inserted(base, after, index=2, label="Новая", values=[5])


def test_clear_cell_classification_separates_empty_zero_and_gap(base):
    empty = deepcopy(base)
    empty["datasets"][0]["values"][0] = None
    assert classify_cleared_cell(
        base, empty, dataset_index=0, category_index=0, ui_text=""
    )["status"] == "EMPTY"
    empty_string = deepcopy(base)
    empty_string["datasets"][0]["values"][0] = ""
    assert classify_cleared_cell(
        base, empty_string, dataset_index=0, category_index=0, ui_text=""
    )["status"] == "EMPTY"
    zero = deepcopy(base)
    zero["datasets"][0]["values"][0] = 0
    assert classify_cleared_cell(
        base, zero, dataset_index=0, category_index=0, ui_text="0"
    )["status"] == "ZERO"
    zero_string = deepcopy(base)
    zero_string["datasets"][0]["values"][0] = "0"
    assert classify_cleared_cell(
        base, zero_string, dataset_index=0, category_index=0, ui_text="0"
    )["status"] == "ZERO_STRING"
    with pytest.raises(CellClearOracleGap):
        classify_cleared_cell(
            base, zero, dataset_index=0, category_index=0, ui_text=""
        )
    broken = deepcopy(base)
    broken["datasets"][1]["values"] = [99, 18]
    with pytest.raises(AssertionError):
        classify_cleared_cell(
            base, broken, dataset_index=0, category_index=0, ui_text="0"
        )
    # bool — подтип int в Python, но не числовая ячейка; строка 'false' — не bool False.
    for invalid, text in ((False, "false"), ("false", "false"), (1, "1")):
        typed = deepcopy(base)
        typed["datasets"][0]["values"][0] = invalid
        with pytest.raises(CellClearOracleGap):
            classify_cleared_cell(
                base, typed, dataset_index=0, category_index=0, ui_text=text
            )


def test_chart_transpose_semantics_roundtrip_and_layout_matrix(base):
    before_item = _item(base)
    after = {
        "dataLabels": ["План", "Факт"],
        "datasets": [
            {"label": "Категория 1", "values": [10, 12]},
            {"label": "Категория 2", "values": [20, 18]},
        ],
    }
    after_item = _item(after, layout=1)
    assert_chart_transpose_semantics(before_item, after_item)
    baseline = [["", "Категория 1", "Категория 2"], ["План", "10", "20"], ["Факт", "12", "18"]]
    assert layout_aware_sheet_matrix(before_item) == baseline
    assert layout_aware_sheet_matrix(after_item) == baseline
    assert chart_data_layout(after_item) != chart_data_layout(before_item)
    restored = deepcopy(base)
    restored_item = _item(restored, layout=0)
    assert chart_data_layout(restored_item) == chart_data_layout(before_item)
    assert_semantic_equal(base, restored, "Обратная транспозиция не сохранила семантику")


def test_data_helpers_reuse_base_save_reopen_without_export_copy():
    source = (ROOT / "tests/ui/charts_data_reuse_async.py").read_text()
    assert "save_reopen" in source, "D-хелперы не импортируют общий save_reopen"
    assert "def save_reopen" not in source, "D-хелперы не должны копировать save_reopen"
    assert "/api/slider_web/export" not in source
    # Наблюдение запросов допустимо, но только как отдельный слушатель, а не копия save_reopen.
    assert source.count('"/api/rest_presentation"') == 1
    assert "mode set" not in source


def test_oracle_uses_required_chart_keys_without_defaults():
    source = (ROOT / "utils/charts_data_reuse_contracts.py").read_text()
    for weak in ('.get("label"', '.get("values"', '.get("dataLabels"'):
        assert weak not in source, f"Обязательный ключ заменён слабым .get: {weak}"


def test_watch_console_reads_dict_location_and_keeps_real_errors():
    """Playwright Python передаёт location словарём; resource-404 отделяем, JS-ошибку не теряем."""
    class FakePage:
        def __init__(self):
            self.handlers = {}

        def on(self, event, handler):
            self.handlers[event] = handler

    class FakeMessage:
        def __init__(self, kind, text, location):
            self.type = kind
            self.text = text
            self.location = location

    page = FakePage()
    errors = _watch_console(page)
    handler = page.handlers["console"]

    handler(FakeMessage("error", "Failed to load resource: 404", {
        "url": "https://staging.example.internal/favicon.ico",
    }))
    assert errors == [], "Известный resource-404 не должен проваливать функциональный сценарий"

    handler(FakeMessage("error", "TypeError: unsafe call", {
        "url": "https://staging.example.internal/frontend/editor-static/assets/index.js",
    }))
    assert errors == [
        "https://staging.example.internal/frontend/editor-static/assets/index.js: TypeError: unsafe call"
    ], "Реальная JS-ошибка должна оставаться видимой"

    handler(FakeMessage("log", "info", {}))
    assert len(errors) == 1, "Не-ошибочные сообщения не попадают в список"

    handler(FakeMessage("error", "resource without location", None))
    assert errors[-1] == "resource without location: resource without location", (
        "Неизвестное сообщение без location не должно молча игнорироваться"
    )


def test_set_payload_projection_keeps_only_bounded_bar_fields():
    """Проекция mode=set не должна сохранять секреты и непроверенные поля запроса."""
    payload = {
        "id_pres": 19213,
        "mode": "set",
        "api": {
            "slides": [{
                "items": [{
                    "type": "chart", "chartType": "bar",
                    "chartData": {
                        "dataLabels": ["Категория 1", "Категория 2"],
                        "datasets": [{"label": "План", "values": [10, 20]}],
                        "contexts": {"data": {"layout": 1, "useTotalDataRow": True}},
                    },
                }]
            }]
        },
        "cover": "secret-value",
        "headers": {"Authorization": "secret"},
    }
    projection = _set_payload_projection(payload)
    assert projection is not None
    assert projection["own_id"] == 19213
    assert projection["bar_count"] == 1
    assert projection["layout"] == 1
    assert projection["useTotalDataRow"] is True
    assert projection["dataLabels"] == ["Категория 1", "Категория 2"]
    assert projection["datasets"] == [{"label": "План", "values": [10, 20]}]
    assert "secret-value" not in str(projection)
    assert "Authorization" not in str(projection)
    assert _set_payload_projection({"mode": "get", "api": {}}) is None
    assert _set_payload_projection({"mode": "set", "api": []}) is None


def test_document_watcher_matches_by_request_identity_not_path():
    """Два одновременных запроса на один path не завершают друг друга."""
    class FakePage:
        def __init__(self):
            self.handlers = {}

        def on(self, event, handler):
            self.handlers[event] = handler

    class FakeRequest:
        method = "POST"
        url = "https://staging.example.internal/api/rest_presentation"

        def __init__(self, own_id, start_time, failure=None):
            self.post_data = (
                '{"id_pres":%d,"mode":"set","api":{"slides":[]},"token":"secret"}' % own_id
            )
            self.start_time = start_time
            self.failure = failure

    class FakeResponse:
        status = 200
        headers = {"set-cookie": "secret-cookie"}

        def __init__(self, request):
            self.request = request

    page = FakePage()
    observations = {}
    _watch_document_requests(page, observations, "control")
    handlers = page.handlers

    first = FakeRequest(19321, 1000.0)
    second = FakeRequest(19396, 1000.1)
    handlers["request"](first)
    handlers["request"](second)
    first_entry, second_entry = observations["control"]["requests"]
    assert first_entry["set_projection"]["own_id"] == 19321
    assert second_entry["set_projection"]["own_id"] == 19396

    handlers["response"](FakeResponse(second))
    assert second_entry["status"] == 200
    assert "response_headers" not in second_entry
    assert "response_finished" not in second_entry, "Заголовки не доказывают получение тела"
    assert first_entry["status"] is None
    assert "response_finished" not in first_entry

    handlers["requestfinished"](second)
    assert second_entry["response_finished"] is True
    assert "response_finished" not in first_entry, "Finished второго не завершает первый"

    wrapper = FakeRequest(19321, 0)
    handlers["response"](FakeResponse(wrapper))
    assert observations["control"]["unmatched"] == 1, "Неоднозначность — UNKNOWN без completion"

    first.failure = "net::ERR_ABORTED"
    handlers["requestfailed"](first)
    assert first_entry["status"] == -1
    assert first_entry["request_failed"] is True
    assert first_entry["failure"] == "net::ERR_ABORTED"

    dumped = str(observations)
    for secret in ("token", "secret", "set-cookie", "secret-cookie"):
        assert secret not in dumped
