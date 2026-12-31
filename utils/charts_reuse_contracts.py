"""Независимое чтение сохранённых моделей для переноса Charts."""
from __future__ import annotations

import json
from copy import deepcopy


def chart_items(payload: dict, chart_type: str) -> list[dict]:
    return [
        item for slide in payload.get("slides", []) for item in slide.get("items", [])
        if item.get("type") == "chart" and item.get("chartType") == chart_type
    ]


def chart_data(item: dict) -> dict:
    data = item["chartData"]
    result = json.loads(data) if isinstance(data, str) else data
    assert isinstance(result, dict), "chartData должен быть объектом"
    return result


def assert_single_value_edit(before: dict, after: dict, expected: int | float) -> None:
    """Меняется только заданное значение; остальные ряды и категории не теряются."""
    old_rows, new_rows = before["datasets"], after["datasets"]
    assert old_rows and len(old_rows) == len(new_rows), "Изменился состав рядов"
    assert after["dataLabels"] == before["dataLabels"], "Изменились категории"
    for index, (old, new) in enumerate(zip(old_rows, new_rows, strict=True)):
        values = list(old["values"])
        if index == 0:
            values[0] = expected
        if index == 0:
            assert type(new["values"][0]) in (int, float), "Число заменено другим типом"
        assert new["values"] == values, f"Изменились посторонние значения ряда {index}"
        assert new["label"] == old["label"], "Изменилось имя ряда"


def table_text_matrix(item: dict) -> list[list[str]]:
    def text(cell: dict) -> str:
        value = cell.get("value", {})
        # m — отображаемый текст; 0 является валидным значением и не должен
        # заменяться на v только потому, что bool(0) is False.
        raw = value.get("m")
        if raw is None or raw == "":
            raw = value.get("v", "")
        templates = cell.get("customFormat", {}).get("label", {}).get("templates", [])
        if not templates:
            return str(raw).strip().replace("\u200b", "")
        return "\n".join(
            f"{t.get('before', '')}{'' if t.get('hideValue') else raw}{t.get('after', '')}"
            for t in templates
        ).strip().replace("\u200b", "")
    return [[text(cell) for cell in row] for row in chart_data(item)["data"]["values"]]


def chart_data_layout(item: dict) -> object:
    """Текущий layout таблицы данных из сохранённой модели (не UI-only)."""
    return (
        chart_data(item)
        .get("contexts", {})
        .get("data", {})
        .get("layout")
    )

def transpose_matrix(matrix: list[list[str]]) -> list[list[str]]:
    """Чисто математическое правило ret[y][x] = src[x][y].

    Не является oracle: ожидаемое состояние UI задаётся отдельно через
    bar_sheet_matrix + DOM-read. Здесь только транспозиция прямоугольника.
    """
    assert matrix and matrix[0], "Пустая матрица не транспонируется"
    width = len(matrix[0])
    assert all(len(row) == width for row in matrix), "Матрица не прямоугольная"
    return [[row[index] for row in matrix] for index in range(width)]

def bar_sheet_matrix(item: dict) -> list[list[str]]:
    """Ожидаемая VISIBLE spreadsheet-матрица bar из datasets/dataLabels.

    По getSpreadsheetCellData (slider-chart-editor.js:50116, offset 1/1):
    row0 = категории (dataLabels, слева пустая ячейка), col0 = имена рядов
    (datasets[].label), внутренние ячейки — значения. Это отдельный UI-контракт,
    НЕ data.values standalone-таблицы.
    """
    content = chart_data(item)
    labels = content["dataLabels"]
    rows = [[str(content_datum) for content_datum in ["", *labels]]]
    rows.extend(
        [str(series["label"]), *(str(value) for value in series["values"])]
        for series in content["datasets"]
    )
    return rows

def assert_dom_spreadsheet(actual: list[list[str]], expected: list[list[str]]) -> None:
    """DOM-read видимой области Data-grid совпал с независимым ожиданием."""
    assert actual == expected, f"Spreadsheet UI не совпал: actual={actual}, expected={expected}"

def _bar_data_projection(content: dict) -> dict:
    """Семантическая проекция: только подписи и числа (без colors/formats/options)."""
    return {
        "dataLabels": content["dataLabels"],
        "datasets": [
            {"label": series["label"], "values": series["values"]}
            for series in content["datasets"]
        ],
    }

def assert_bar_data_preserved(before: dict, after: dict) -> None:
    """Семантические данные bar (labels+values, dataLabels) сохранены после save.

    Метаданные (colors/options/formats/initialColor) не входят в этот oracle:
    после первого UI-render/save они нормализуются (например formats [] →
    [None×n]), что не меняет подписи и числа. Это отдельное наблюдение, не
    продуктовый дефект без отдельного control save-without-transpose.
    """
    assert _bar_data_projection(after) == _bar_data_projection(before), (
        "transpose_sheet изменил подписи или числовые данные сохранённой bar-модели"
    )

def assert_data_layout(before: dict, after: dict, *, changed: bool) -> None:
    """Проверка contexts.data.layout: переключён (один sheet) или возвращён (два)."""
    before_layout = chart_data_layout(before)
    after_layout = chart_data_layout(after)
    if changed:
        assert after_layout != before_layout, (
            f"Layout не переключился: {before_layout} -> {after_layout}"
        )
    else:
        assert after_layout == before_layout, (
            f"Двойная транспозиция не вернула layout: {before_layout} -> {after_layout}"
        )

def assert_label_edit(
    before: dict,
    after: dict,
    *,
    dataset_index: int,
    category_index: int,
    new_dataset_label: str,
    new_category_label: str,
) -> None:
    """Ровно два изменения: имя одного ряда и имя одной категории.

    Все остальные labels и ВСЕ числовые значения обязаны сохраниться.
    """
    old_rows, new_rows = before["datasets"], after["datasets"]
    assert len(old_rows) == len(new_rows), "Изменился состав рядов"

    old_labels = before["dataLabels"]
    new_labels = after["dataLabels"]
    assert len(old_labels) == len(new_labels), "Изменилось число категорий"

    assert 0 <= dataset_index < len(old_rows), "Неверный индекс ряда"
    assert 0 <= category_index < len(old_labels), "Неверный индекс категории"

    assert new_rows[dataset_index]["label"] == new_dataset_label, "Имя ряда не задано"
    assert old_rows[dataset_index]["label"] != new_dataset_label, "Имя ряда не изменилось"
    assert new_labels[category_index] == new_category_label, "Имя категории не задано"
    assert old_labels[category_index] != new_category_label, "Имя категории не изменилось"

    for index, (old, new) in enumerate(zip(old_rows, new_rows, strict=True)):
        assert new["values"] == old["values"], f"Изменились значения ряда {index}"
        expected_label = (
            new_dataset_label if index == dataset_index else old["label"]
        )
        assert new["label"] == expected_label, f"Постороннее имя ряда {index} изменено"

    for index, (old, new) in enumerate(zip(old_labels, new_labels, strict=True)):
        expected = new_category_label if index == category_index else old
        assert new == expected, f"Посторонняя категория {index} изменена"


TABLE_FILL_MODES = ("solid", "gradient")


def _theme_defaults(item: dict) -> dict:
    content = chart_data(item)
    defaults = (
        content.get("contexts", {})
        .get("theme", {})
        .get("colorScheme", {})
        .get("defaults", {})
    )
    return defaults if isinstance(defaults, dict) else {}


def _mode_colors(defaults: dict, mode: str) -> list[dict] | None:
    spec = defaults.get(mode)
    if not isinstance(spec, dict):
        return None
    colors = spec.get("colors")
    if not isinstance(colors, list) or not colors:
        return None
    if not all(isinstance(color, dict) for color in colors):
        return None
    return colors


def chart_theme_from_table(item: dict) -> dict[str, list[bool]]:
    """Строгие флаги «заливка из таблицы» в сохранённой теме диаграммы.

    Независимый oracle по серверному JSON. Путь подтверждён исходником editor
    stage 38cb6ebf1548ff0fb30e6ee47858aa08ae667b04:
    lib/Chart/tableFill.ts: setTableFill → theme.setProp(
    'colorScheme.defaults.<mode>.colors', colors.map(...fromTable));
    slider-chart-editor.js:32721 DataThemeService.setProp → setContext('theme', local).

    Принимается только bool. Строка ('false'), число и отсутствующий флаг не
    приводятся к False: в source используется `color.fromTable ?? defaultOptions.fromTable`,
    то есть отсутствие флага означает наследование, а не доказанный false.
    Режим без валидного непустого списка цветов omit'ится — предикат тогда
    считает состояние несовпадающим, а assert падает.
    """
    defaults = _theme_defaults(item)
    result: dict[str, list[bool]] = {}
    for mode in TABLE_FILL_MODES:
        colors = _mode_colors(defaults, mode)
        if colors is None:
            continue
        flags = [color.get("fromTable") for color in colors]
        if not all(isinstance(flag, bool) for flag in flags):
            continue
        result[mode] = flags
    return result


def _assert_fill_state(state: dict[str, list[bool]], expected: bool) -> None:
    assert set(state) == set(TABLE_FILL_MODES), (
        "Тема должна содержать оба режима colorScheme.defaults.{solid,gradient}.colors"
    )
    for mode in TABLE_FILL_MODES:
        flags = state[mode]
        assert flags, f"Пустой список цветов режима {mode}"
        assert all(flag is expected for flag in flags), (
            f"Неоднородный или нестрогий fromTable в режиме {mode}: {flags!r}"
        )


def table_fill_matches(item: dict, expected: bool) -> bool:
    """Предикат async-ожидания: оба режима, непустые палитры, строгий bool."""
    state = chart_theme_from_table(item)
    if set(state) != set(TABLE_FILL_MODES):
        return False
    return all(bool(flags) and all(flag is expected for flag in flags)
               for flags in state.values())


def assert_undo_restores_baseline(baseline: dict, item: dict) -> None:
    """Undo — обратимость: сохранённый chartData обязан равняться baseline ДО toggle.

    Наследование без локального override принимается только как точное
    совпадение с исходным baseline. Удаление уже существующего explicit
    override или повреждение флагов не проходит: искусственные default-поля
    не подставляются.
    """
    assert chart_data(item) == baseline, (
        "Undo не восстановил точный chartData baseline до переключения"
    )

THEME_DEFAULTS_PATH = ("contexts", "theme", "colorScheme", "defaults")


def _defaults_at(data: dict) -> dict | None:
    node = data
    for key in THEME_DEFAULTS_PATH:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node if isinstance(node, dict) else None


def _theme_path_node(result: dict) -> tuple[list[tuple[dict, str]], object] | None:
    """Пройти только зафиксированный путь темы; вернуть цепочку родителей и узел."""
    parents: list[tuple[dict, str]] = []
    node = result
    for key in THEME_DEFAULTS_PATH:
        if not isinstance(node, dict) or key not in node:
            return None
        parents.append((node, key))
        node = node[key]
    return parents, node


def _drop_empty_children(node: object) -> None:
    """Удалить пустые словари-дети в терминальном узле темы."""
    if not isinstance(node, dict):
        return
    for key in list(node):
        child = node[key]
        if isinstance(child, dict) and not child:
            del node[key]


def _drop_empty_ancestors(parents: list[tuple[dict, str]]) -> None:
    """Поднять удаление пустого узла вверх до первого непустого родителя."""
    for parent, key in reversed(parents):
        del parent[key]
        if parent:  # родитель сохранил другие поля — выше подниматься не надо
            break


def _prune_theme_path(result: dict) -> dict:
    """Чистить пустые контейнеры ТОЛЬКО по пути contexts/theme/colorScheme/defaults."""
    walked = _theme_path_node(result)
    if walked is None:
        return result
    parents, node = walked
    _drop_empty_children(node)
    if isinstance(node, dict) and not node:
        _drop_empty_ancestors(parents)
    return result


def _chart_core(data: dict) -> dict:
    """Данные и тема без сравниваемых отдельно colors режимов solid/gradient.

    Исключаются только `colors` этих двух режимов по пути
    contexts/theme/colorScheme/defaults. Все остальные поля defaults
    (including mode.other-property) и любые пустые коллекции вне темы
    остаются в сравнении и не могут быть скрыты нормализацией.
    """
    result = deepcopy(data)
    defaults = _defaults_at(result)
    if isinstance(defaults, dict):
        for mode in TABLE_FILL_MODES:
            spec = defaults.get(mode)
            if isinstance(spec, dict):
                spec.pop("colors", None)
    return _prune_theme_path(result)


def _colors_without_flag(data: dict) -> dict:
    """Палитры режимов без поля fromTable — для сверки остальных свойств цвета."""
    defaults = _theme_defaults({"chartData": data})
    return {
        mode: [
            {key: value for key, value in color.items() if key != "fromTable"}
            for color in _mode_colors(defaults, mode)
        ]
        for mode in TABLE_FILL_MODES
        if _mode_colors(defaults, mode) is not None
    }


def assert_only_table_fill_changed(before: dict, after: dict, expected: bool) -> None:
    """Независимая нормализованная сверка: изменились только флаги fromTable.

    before снимается ДО переключения. Требуются оба режима со строгими флагами:
    наследуемое состояние без локальных палитр здесь не подменяется выдуманными
    полями — для Undo используется точная обратимость
    (:func:`assert_undo_restores_baseline`). Нормализация убирает только colors
    режимов solid/gradient и пустые контейнеры по пути темы; всё остальное
    (данные, категории, серии, сторонние поля defaults) сравнивается как есть.
    """
    _assert_fill_state(chart_theme_from_table({"chartData": after}), expected)
    assert _chart_core(before) == _chart_core(after), (
        "Изменились данные диаграммы, категории, серии или остальная тема"
    )
    old_colors, new_colors = _colors_without_flag(before), _colors_without_flag(after)
    if old_colors and new_colors:
        assert old_colors == new_colors, (
            "Изменились свойства цветов, кроме fromTable"
        )


def assert_table_fill_state(item: dict, expected: bool, before: dict | None = None) -> None:
    """Оба режима однородны; при заданном before — только fromTable может отличаться."""
    state = chart_theme_from_table(item)
    _assert_fill_state(state, expected)
    if before is not None:
        assert_only_table_fill_changed(before, chart_data(item), expected)
