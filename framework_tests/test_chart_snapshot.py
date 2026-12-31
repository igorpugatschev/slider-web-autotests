"""Контракт пассивного чтения chartController из React-дерева диаграммы."""

from __future__ import annotations

from typing import Any

import pytest

from tests.ui.helpers.chart_snapshot import (
    DEFAULT_MESSAGE,
    chart_controller_snapshot,
)


class RecordingLocator:
    """Подставной locator: запоминает выражение и аргумент, отдаёт заданный результат."""

    def __init__(self, result: Any = None) -> None:
        self.result = result
        self.expression: str | None = None
        self.arg: Any = None

    def evaluate(self, expression: str, arg: Any = None) -> Any:
        self.expression = expression
        self.arg = arg
        return self.result


def _expression(message: str = DEFAULT_MESSAGE) -> str:
    locator = RecordingLocator()
    chart_controller_snapshot(locator, "return {ok:true};")
    assert locator.expression is not None
    return locator.expression


def test_helper_walks_react_fiber_to_chart_controller() -> None:
    expression = _expression()

    assert "k => k.startsWith('__reactFiber$')" in expression
    assert "chartController" in expression
    assert "n < 15" in expression
    assert "i < 25" in expression


def test_helper_inserts_body_inside_controller_scope() -> None:
    locator = RecordingLocator()
    body = "return {scale:cc.scaleFactor};"

    chart_controller_snapshot(locator, body)

    assert locator.expression is not None
    controller_line = locator.expression.index("const cc =")
    body_line = locator.expression.index(body)
    throw_line = locator.expression.index("throw new Error")
    assert controller_line < body_line < throw_line


def test_helper_raises_default_message_when_controller_is_absent() -> None:
    assert f"throw new Error({DEFAULT_MESSAGE!r}" not in _expression()
    assert DEFAULT_MESSAGE in _expression()


def test_helper_uses_custom_failure_message() -> None:
    locator = RecordingLocator()

    chart_controller_snapshot(locator, "return {};", message="Недоступна геометрия столбца")

    assert locator.expression is not None
    assert "Недоступна геометрия столбца" in locator.expression
    assert DEFAULT_MESSAGE not in locator.expression


def test_helper_passes_argument_and_returns_result() -> None:
    locator = RecordingLocator(result={"ok": True})

    result = chart_controller_snapshot(locator, "return {ok:true};", arg=[1, 2])

    assert result == {"ok": True}
    assert locator.arg == [1, 2]


def test_helper_starts_from_element_that_owns_fiber() -> None:
    expression = _expression()

    assert "element.parentElement" in expression
    assert "(element, arg)" in expression


def test_helper_keeps_body_verbatim() -> None:
    body = "const ch = cc.currentChart; return {width: ch.width};"

    locator = RecordingLocator()
    chart_controller_snapshot(locator, body)

    assert locator.expression is not None
    assert body in locator.expression


@pytest.mark.parametrize("message", ["Нет пассивного chart reference", "Нет данных"])
def test_helper_message_is_quoted_for_javascript(message: str) -> None:
    locator = RecordingLocator()

    chart_controller_snapshot(locator, "return {};", message=message)

    assert locator.expression is not None
    assert f'"{message}"' in locator.expression
