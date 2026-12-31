"""Контракт синхронности алгоритмов размеров таблиц в main и worker bundle."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest


FUNCTIONS = (
    "getTableDisplayBaseRowSize",
    "getTableDisplayBaseRows",
    "getTableCellMaxBorderWidth",
    "measureTableCellTextHeight",
    "measureTableCellMinWidth",
    "calculateTableMinColumnWidths",
    "calculateTableMinOuterWidth",
    "calculateEmbedColumnSizes",
    "calculateEmbedTextRowHeights",
    "calculateEmbedMinContentHeight",
    "calculateEmbedTableMinOuterHeight",
    "calculateEmbedTableSizes",
)


def _editor_root() -> Path:
    configured = os.getenv("SLIDER_WEB_EDITOR_ROOT")
    candidates = [
        Path(configured).expanduser() if configured else None,
        Path(__file__).resolve().parents[2] / "slider-web-editor",
        Path("/Volumes/SliderCS/slider/slider-web-editor"),
    ]
    for candidate in candidates:
        if candidate and (candidate / "src/packages/chart/slider-chart-editor.js").is_file():
            return candidate
    pytest.skip("SLIDER_WEB_EDITOR_ROOT недоступен: source parity проверить нельзя")


def _extract_function(source: str, name: str) -> str:
    matches = list(re.finditer(rf"function\s+{re.escape(name)}\s*\(", source))
    assert len(matches) == 1, f"Ожидалась одна функция {name}, найдено {len(matches)}"
    start = matches[0].start()
    opening = source.find("{", matches[0].end())
    assert opening >= 0, f"Не найдено тело функции {name}"
    depth = 0
    quote: str | None = None
    escaped = False
    for index in range(opening, len(source)):
        char = source[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in {'"', "'", "`"}:
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start : index + 1]
    raise AssertionError(f"Не найден конец функции {name}")


def _normalize(source: str) -> str:
    source = re.sub(r"\b([A-Za-z_$][\w$]*)\$\d+\b", r"\1", source)
    return re.sub(r"\s+", "", source)


def test_editor_table_sizing_functions_match_main_and_worker_bundles():
    root = _editor_root()
    main = (root / "src/packages/chart/slider-chart-editor.js").read_text(encoding="utf-8")
    worker = (root / "src/packages/chart/slider-chart-editor-worker.js").read_text(encoding="utf-8")
    mismatches = [
        name
        for name in FUNCTIONS
        if _normalize(_extract_function(main, name))
        != _normalize(_extract_function(worker, name))
    ]
    assert not mismatches, f"Sizing-алгоритмы main/worker расходятся: {mismatches}"


def test_editor_chart_worker_is_wired_to_worker_bundle():
    root = _editor_root()
    source = (root / "src/lib/Chart/workers/chartData.worker.ts").read_text(encoding="utf-8")
    assert "slider-chart-editor-worker" in source
    assert "createDataController" in source
