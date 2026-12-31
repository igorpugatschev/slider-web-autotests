"""Небольшие визуальные и CDP oracles для UI-проверок редактора."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import cast

from playwright.sync_api import CDPSession, Locator


_COMPUTED_VISUAL_STATE_SCRIPT = """
element => {
    const style = window.getComputedStyle(element);
    return {
        background: style.background,
        backgroundImage: style.backgroundImage,
        visibility: style.visibility,
        opacity: style.opacity,
    };
}
"""


def read_computed_visual_state(locator: Locator) -> dict[str, str]:
    """Прочитать CSS-состояние, которое видно пользователю в браузере."""
    return cast(dict[str, str], locator.evaluate(_COMPUTED_VISUAL_STATE_SCRIPT))


def assert_fully_inside(
    inner: Locator,
    outer: Locator,
    *,
    tolerance_px: float = 1.0,
) -> None:
    """Проверить, что границы ``inner`` не выходят за ``outer``."""
    inner_box = inner.bounding_box()
    outer_box = outer.bounding_box()
    assert inner_box is not None, "Не удалось определить границы внутреннего элемента"
    assert outer_box is not None, "Не удалось определить границы внешнего элемента"

    assert inner_box["x"] >= outer_box["x"] - tolerance_px, "left overflow"
    assert (
        inner_box["x"] + inner_box["width"]
        <= outer_box["x"] + outer_box["width"] + tolerance_px
    ), "right overflow"
    assert inner_box["y"] >= outer_box["y"] - tolerance_px, "top overflow"
    assert (
        inner_box["y"] + inner_box["height"]
        <= outer_box["y"] + outer_box["height"] + tolerance_px
    ), "bottom overflow"


@contextmanager
def capture_cdp_requests(
    cdp_session: CDPSession,
    *,
    url_fragment: str,
) -> Iterator[list[dict[str, object]]]:
    """Собрать CDP-запросы, URL которых содержит заданный фрагмент."""
    captured: list[dict[str, object]] = []

    def on_request(event: dict[str, object]) -> None:
        request = event.get("request")
        if not isinstance(request, dict):
            return

        url = request.get("url")
        if isinstance(url, str) and url_fragment in url:
            captured.append(cast(dict[str, object], request))

    cdp_session.send("Network.enable")
    cdp_session.on("Network.requestWillBeSent", on_request)
    try:
        yield captured
    finally:
        cdp_session.remove_listener("Network.requestWillBeSent", on_request)
