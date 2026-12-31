"""Чистые oracle для переноса данных и структуры bar (слот D).

Ни один oracle не читает DOM, не вызывает spreadsheet/controller/store и не
использует серверные mutate-помощники. На вход подаются уже сохранённые
модели chartData и DOM-матрицы, снятые только чтением.
"""
from __future__ import annotations

from copy import deepcopy

from utils.charts_reuse_contracts import (
    chart_data, chart_data_layout, bar_sheet_matrix, transpose_matrix,
)


class CellClearOracleGap(AssertionError):
    """Типизированный пробел oracle для ручной очистки числовой ячейки."""


def _datasets_projection(rows: list[dict]) -> list[dict]:
    return [
        {"label": row["label"], "values": list(row["values"])}
        for row in rows
    ]


def semantic_projection(content: dict) -> dict:
    """Семантическая проекция bar: только подписи и числа."""
    return {
        "dataLabels": list(content["dataLabels"]),
        "datasets": _datasets_projection(content["datasets"]),
    }


def assert_semantic_equal(before: dict, after: dict, message: str) -> None:
    assert semantic_projection(after) == semantic_projection(before), message


def insert_matrix_row(
    matrix: list[list[str]], row_index: int, row: list[str],
) -> list[list[str]]:
    """Вставить строку в ожидаемую DOM-матрицу по абсолютному индексу."""
    width = len(matrix[0])
    assert 0 <= row_index <= len(matrix), "Индекс вставки строки вне границ"
    assert len(row) == width, "Ширина вставленной строки не совпадает с матрицей"
    return matrix[:row_index] + [list(row)] + matrix[row_index:]


def replace_matrix_row(
    matrix: list[list[str]], row_index: int, row: list[str],
) -> list[list[str]]:
    assert 0 <= row_index < len(matrix), "Индекс замены строки вне границ"
    assert len(row) == len(matrix[0]), "Ширина заменяемой строки не совпадает"
    result = deepcopy(matrix)
    result[row_index] = list(row)
    return result


def insert_matrix_column(
    matrix: list[list[str]], column_index: int, column: list[str],
) -> list[list[str]]:
    """Вставить столбец в ожидаемую DOM-матрицу по абсолютному индексу."""
    height = len(matrix)
    assert 0 <= column_index <= len(matrix[0]), "Индекс вставки столбца вне границ"
    assert len(column) == height, "Высота вставленного столбца не совпадает"
    return [
        row[:column_index] + [column[index]] + row[column_index:]
        for index, row in enumerate(matrix)
    ]


def replace_matrix_column(
    matrix: list[list[str]], column_index: int, column: list[str],
) -> list[list[str]]:
    height = len(matrix)
    assert 0 <= column_index < len(matrix[0]), "Индекс замены столбца вне границ"
    assert len(column) == height, "Высота заменяемого столбца не совпадает"
    return [
        row[:column_index] + [column[index]] + row[column_index + 1:]
        for index, row in enumerate(matrix)
    ]


def assert_row_inserted(
    before: dict,
    after: dict,
    *,
    index: int,
    label: str,
    values: list[object],
) -> None:
    """Ровно одна новая строка (ряд) с заданными подписью и значениями."""
    old_rows = before["datasets"]
    new_rows = after["datasets"]
    assert len(new_rows) == len(old_rows) + 1, "Число рядов изменилось не на один"
    assert 0 <= index < len(new_rows), "Неверный индекс вставленного ряда"
    assert new_rows[index]["label"] == label, "Имя вставленного ряда не сохранено"
    assert new_rows[index]["values"] == list(values), "Значения вставленного ряда не сохранены"
    expected = _datasets_projection(old_rows)
    expected.insert(index, {"label": label, "values": list(values)})
    assert _datasets_projection(new_rows) == expected, "Исходные ряды изменены или перемешаны"
    assert after["dataLabels"] == before["dataLabels"], "Категории изменены при вставке ряда"


def assert_column_inserted(
    before: dict,
    after: dict,
    *,
    index: int,
    label: str,
    values: list[object],
) -> None:
    """Ровно один новый столбец (категория) с заданными значениями рядов."""
    old_labels = before["dataLabels"]
    new_labels = after["dataLabels"]
    old_rows = before["datasets"]
    new_rows = after["datasets"]
    assert len(values) == len(old_rows), (
        f"Тестовые данные столбца: {len(values)} значений на {len(old_rows)} рядов"
    )
    assert len(new_labels) == len(old_labels) + 1, "Число категорий изменилось не на один"
    assert 0 <= index < len(new_labels), "Неверный индекс вставленной категории"
    assert new_labels[index] == label, "Имя вставленной категории не сохранено"
    assert len(new_rows) == len(old_rows), "Изменилось число рядов при вставке категории"
    expected_labels = list(old_labels)
    expected_labels.insert(index, label)
    assert new_labels == expected_labels, "Исходные категории изменены или перемешаны"
    for row_index, (old, new) in enumerate(zip(old_rows, new_rows, strict=True)):
        assert new["label"] == old["label"], f"Имя ряда {row_index} изменено"
        expected_values = list(old["values"])
        expected_values.insert(index, values[row_index])
        assert new["values"] == expected_values, (
            f"Значения ряда {row_index} изменены при вставке категории"
        )


def total_row_flag(item: dict) -> bool:
    """Сериализованный признак строки 100%; отсутствие поля означает выключено."""
    content = chart_data(item)
    contexts = content.get("contexts")
    if not isinstance(contexts, dict):
        return False
    data = contexts.get("data")
    if not isinstance(data, dict) or "useTotalDataRow" not in data:
        return False
    value = data["useTotalDataRow"]
    assert type(value) is bool, (
        f"useTotalDataRow ожидает bool, получено {type(value).__name__}: {value!r}"
    )
    return value


def single_inserted_row(
    baseline: list[list[str]], shown: list[list[str]],
) -> tuple[int, list[str]]:
    """Найти единственную вставленную строку, не меняя остальные строки."""
    assert len(shown) == len(baseline) + 1, (
        f"Ожидалась ровно одна добавленная строка: {len(baseline)} -> {len(shown)}"
    )
    for index in range(len(shown)):
        if shown[:index] + shown[index + 1:] == baseline:
            candidate = shown[index]
            assert any(cell.strip() for cell in candidate), "Добавленная строка пуста"
            return index, candidate
    raise AssertionError("Добавленная строка не выявлена: изменились исходные строки")


def assert_total_row_shown(
    before_item: dict,
    shown_item: dict,
    *,
    baseline_matrix: list[list[str]],
    shown_matrix: list[list[str]],
) -> list[str]:
    """Показ строки 100%: модель данных прежняя, одна строка добавлена в UI."""
    assert total_row_flag(before_item) is False, "Исходное состояние строки 100% не выключено"
    assert total_row_flag(shown_item) is True, "Признак useTotalDataRow не сохранён"
    assert chart_data_layout(shown_item) == chart_data_layout(before_item), "Layout изменён"
    assert_semantic_equal(
        chart_data(before_item), chart_data(shown_item),
        "Строка 100% изменила подписи или значения исходных данных",
    )
    _, extra = single_inserted_row(baseline_matrix, shown_matrix)
    # Число рядов в сохранённой модели не растёт: строка 100% — не dataset.
    assert len(chart_data(shown_item)["datasets"]) == len(chart_data(before_item)["datasets"])
    return extra


def assert_total_row_hidden(
    before_item: dict,
    hidden_item: dict,
    *,
    baseline_matrix: list[list[str]],
    hidden_matrix: list[list[str]],
) -> None:
    """Скрытие строки 100% возвращает исходную модель и исходную UI-матрицу."""
    assert total_row_flag(hidden_item) is False, "Признак useTotalDataRow не снят"
    assert chart_data_layout(hidden_item) == chart_data_layout(before_item), "Layout не возвращён"
    assert_semantic_equal(
        chart_data(before_item), chart_data(hidden_item),
        "Скрытие строки 100% изменило исходные данные",
    )
    assert hidden_matrix == baseline_matrix, "UI-матрица не вернулась к исходной"


def assert_long_label(
    before: dict,
    after: dict,
    *,
    target: str,
    index: int,
    value: str,
) -> None:
    """Одна подпись (>=300 символов) заменена точно, остальные данные прежние."""
    assert target in ("dataset", "category"), "Неизвестный тип подписи"
    assert len(value) >= 300, "Подпись короче границы длинного значения"
    if target == "dataset":
        rows = after["datasets"]
        assert 0 <= index < len(rows), "Неверный индекс ряда"
        assert rows[index]["label"] == value, "Длинное имя ряда не сохранено точно"
    else:
        labels = after["dataLabels"]
        assert 0 <= index < len(labels), "Неверный индекс категории"
        assert labels[index] == value, "Длинная категория не сохранена точно"
    expected = deepcopy(before)
    if target == "dataset":
        expected["datasets"][index]["label"] = value
        assert before["datasets"][index]["label"] != value, "Имя ряда не изменилось"
    else:
        expected["dataLabels"][index] = value
        assert before["dataLabels"][index] != value, "Категория не изменилась"
    assert_semantic_equal(expected, after, "Длинная подпись изменила другие данные")


def _assert_only_target_cell_changed(
    old_rows: list,
    new_rows: list,
    dataset_index: int,
    category_index: int,
) -> None:
    """Подтвердить, что очищена ровно одна ячейка и структура не изменилась."""
    assert len(new_rows) == len(old_rows), "Очистка изменила число рядов"
    for row_index, (old, new) in enumerate(zip(old_rows, new_rows, strict=True)):
        assert new["label"] == old["label"], f"Имя ряда {row_index} изменено"
        for cell_index, (old_value, new_value) in enumerate(
            zip(old["values"], new["values"], strict=True)
        ):
            if row_index == dataset_index and cell_index == category_index:
                continue
            assert new_value == old_value, (
                f"Изменена посторонняя ячейка {row_index}/{cell_index}"
            )


_CLEARED_CELL_STATUSES = {
    ("", "none", ""): "EMPTY",
    ("", "string", ""): "EMPTY",
    ("0", "number", "0"): "ZERO",
    ("0", "string", "0"): "ZERO_STRING",
}


def _raw_kind(raw) -> str:
    """Тип сериализованного значения без сведения bool к числу."""
    if raw is None:
        return "none"
    if type(raw) is str:
        return "string"
    if type(raw) in (int, float):
        return "number"
    return "other"


def _cleared_cell_status(raw, text: str) -> str:
    """Разделить пустое значение, число 0 и строковый ноль."""
    kind = _raw_kind(raw)
    if kind == "string" and raw in ("", "0"):
        key = (text, kind, raw)
    elif kind == "number":
        key = (text, kind, "0" if raw == 0 else raw)
    else:
        key = (text, kind, "")
    status = _CLEARED_CELL_STATUSES.get(key)
    if status is not None:
        return status
    raise CellClearOracleGap(
        "Типизированный пробел oracle очистки: "
        f"serialized={raw!r}, ui_text={text!r}. "
        "Требуется characterized actual до продуктового вердикта."
    )


def classify_cleared_cell(
    before: dict,
    after: dict,
    *,
    dataset_index: int,
    category_index: int,
    ui_text: str,
) -> dict:
    """Классифицировать ручную очистку ячейки без навязывания AI-инварианта.

    Пустое значение, число 0 и строка разделены. Несовпадение serialized и UI
    возвращает typed gap, а не продуктовый FAIL.
    """
    old_rows = before["datasets"]
    new_rows = after["datasets"]
    assert 0 <= dataset_index < len(old_rows), "Неверный индекс ряда"
    assert 0 <= category_index < len(old_rows[dataset_index]["values"]), "Неверный индекс категории"
    assert after["dataLabels"] == before["dataLabels"], "Очистка изменила категории"
    _assert_only_target_cell_changed(old_rows, new_rows, dataset_index, category_index)
    raw = new_rows[dataset_index]["values"][category_index]
    text = str(ui_text).strip()
    return {"status": _cleared_cell_status(raw, text), "serialized": raw, "ui_text": text}


def layout_aware_sheet_matrix(item: dict) -> list[list[str]]:
    """Ожидаемая UI-матрица с учётом layout из сохранённой модели."""
    matrix = bar_sheet_matrix(item)
    layout = chart_data_layout(item)
    if layout == 0:
        return matrix
    if layout == 1:
        return transpose_matrix(matrix)
    raise AssertionError(f"Неподдерживаемый layout: {layout!r}")


def assert_chart_transpose_semantics(before_item: dict, after_item: dict) -> None:
    """transpose_chart: роли series/categories меняются, значения транспонируются."""
    before = chart_data(before_item)
    after = chart_data(after_item)
    old_rows = before["datasets"]
    expected_labels = [row["label"] for row in old_rows]
    assert after["dataLabels"] == expected_labels, "Новые категории — не старые имена рядов"
    assert len(after["datasets"]) == len(before["dataLabels"]), "Число рядов не равно числу старых категорий"
    for index, (category, row) in enumerate(zip(before["dataLabels"], after["datasets"], strict=True)):
        assert row["label"] == category, f"Имя нового ряда {index} не старая категория"
        expected_values = [
            old_rows[series_index]["values"][index]
            for series_index in range(len(old_rows))
        ]
        assert row["values"] == expected_values, f"Значения нового ряда {index} не транспонированы"
    assert chart_data_layout(after_item) != chart_data_layout(before_item), "Layout не переключился"
