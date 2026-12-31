"""Чистый oracle для создания bar через UI (4 направления + отмена).

Направление сериализуется в chartData.chartOptions. Основание (read-only source,
SHA editor 38cb6ebf/stage 9adb6c1b, chart-файлы не менялись):
- src/lib/Chart/variants.tsx:101 DEFAULT_CHART_ANGLES_ORDER = [0, 270, 90, 180]
  — это порядок кнопок data-testid='chart-button' в ChartPopover.getVariants;
- src/packages/chart/slider-chart-editor.js:89585
  ANGLE_TO_DIRECTION_MAP = {0:'up', 90:'right', 180:'down', 270:'left'};
- там же getChartOptions (89882): up/down -> indexAxis 'x', left/right -> 'y'.

Oracle не читает DOM и не вызывает контроллер/стор приложения.
"""
from __future__ import annotations

from utils.charts_reuse_contracts import chart_data, chart_items


# Порядок кнопок popover'а совпадает с DEFAULT_CHART_ANGLES_ORDER.
ANGLE_BY_BUTTON_INDEX = (0, 270, 90, 180)
DIRECTION_BY_ANGLE = {0: "up", 270: "left", 90: "right", 180: "down"}
INDEX_AXIS_BY_DIRECTION = {"up": "x", "down": "x", "left": "y", "right": "y"}


def all_chart_items(payload: dict) -> list[dict]:
    """Все объекты типа chart независимо от chartType (для проверки отмены)."""
    return [
        item
        for slide in payload.get("slides", [])
        for item in slide.get("items", [])
        if item.get("type") == "chart"
    ]


def expected_direction(button_index: int) -> str:
    if type(button_index) is not int or button_index not in range(len(ANGLE_BY_BUTTON_INDEX)):
        raise ValueError("Недопустимый индекс кнопки направления")
    angle = ANGLE_BY_BUTTON_INDEX[button_index]
    return DIRECTION_BY_ANGLE[angle]


def assert_created_direction(payload: dict, button_index: int) -> dict:
    """Ровно один bar, его direction и indexAxis соответствуют выбранной кнопке."""
    items = chart_items(payload, "bar")
    assert len(items) == 1, f"Ожидался ровно один bar, получено {len(items)}"
    expected = expected_direction(button_index)
    options = chart_data(items[0])["chartOptions"]
    assert options["direction"] == expected, (
        f"Направление {options['direction']!r} не совпадает с ожидаемым {expected!r}"
    )
    assert options["indexAxis"] == INDEX_AXIS_BY_DIRECTION[expected], (
        f"indexAxis {options['indexAxis']!r} не совпадает с ожидаемым для {expected}"
    )
    return items[0]


def assert_no_chart_created(payload: dict) -> None:
    charts = all_chart_items(payload)
    assert not charts, f"Диаграмма создана при отмене: {len(charts)} объектов"
