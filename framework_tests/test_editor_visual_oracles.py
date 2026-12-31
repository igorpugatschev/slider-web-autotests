"""Контракты небольших visual/CDP oracles для UI-тестов редактора."""

from __future__ import annotations

from collections.abc import Callable

import pytest


from tests.ui.editor_visual_oracles import (
    assert_fully_inside,
    capture_cdp_requests,
    read_computed_visual_state,
)


class _ComputedStyleLocator:
    def evaluate(self, expression: str) -> dict[str, str]:
        assert "getComputedStyle" in expression
        return {
            "background": "rgb(20, 30, 40) none repeat scroll 0% 0% / auto padding-box border-box",
            "backgroundImage": "none",
            "visibility": "visible",
            "opacity": "0.75",
        }


class _BoxLocator:
    def __init__(self, box: dict[str, float]) -> None:
        self._box = box

    def bounding_box(self) -> dict[str, float]:
        return self._box


class _CDPSession:
    def __init__(self) -> None:
        self.listeners: dict[str, list[Callable[[dict[str, object]], None]]] = {}
        self.sent_commands: list[str] = []

    def send(self, method: str) -> dict[str, object]:
        self.sent_commands.append(method)
        return {}

    def on(self, event: str, listener: Callable[[dict[str, object]], None]) -> None:
        self.listeners.setdefault(event, []).append(listener)

    def remove_listener(self, event: str, listener: Callable[[dict[str, object]], None]) -> None:
        self.listeners[event].remove(listener)

    def emit(self, event: str, payload: dict[str, object]) -> None:
        for listener in list(self.listeners.get(event, [])):
            listener(payload)


def test_read_computed_visual_state_returns_browser_visual_properties() -> None:
    assert read_computed_visual_state(_ComputedStyleLocator()) == {
        "background": "rgb(20, 30, 40) none repeat scroll 0% 0% / auto padding-box border-box",
        "backgroundImage": "none",
        "visibility": "visible",
        "opacity": "0.75",
    }


@pytest.mark.parametrize(
    ("inner_box", "edge"),
    [
        ({"x": 8, "y": 20, "width": 20, "height": 20}, "left"),
        ({"x": 80, "y": 20, "width": 22, "height": 20}, "right"),
        ({"x": 20, "y": 8, "width": 20, "height": 20}, "top"),
        ({"x": 20, "y": 80, "width": 20, "height": 22}, "bottom"),
    ],
)
def test_assert_fully_inside_reports_each_overflow_edge(
    inner_box: dict[str, float], edge: str
) -> None:
    with pytest.raises(AssertionError, match=edge):
        assert_fully_inside(
            _BoxLocator(inner_box),
            _BoxLocator({"x": 10, "y": 10, "width": 90, "height": 90}),
        )


def test_capture_cdp_requests_filters_urls_and_removes_its_listener() -> None:
    session = _CDPSession()

    with capture_cdp_requests(
        session,
        url_fragment="/capture-target",
    ) as requests:
        session.emit(
            "Network.requestWillBeSent",
            {"request": {"url": "/capture-target", "method": "GET"}},
        )
        session.emit(
            "Network.requestWillBeSent",
            {"request": {"url": "https://staging.example.internal/api/v1/auth/login", "method": "POST"}},
        )

    session.emit(
        "Network.requestWillBeSent",
        {"request": {"url": "/capture-target", "method": "PATCH"}},
    )

    assert session.sent_commands == ["Network.enable"]
    assert requests == [
        {"url": "/capture-target", "method": "GET"}
    ]
    assert session.listeners["Network.requestWillBeSent"] == []
