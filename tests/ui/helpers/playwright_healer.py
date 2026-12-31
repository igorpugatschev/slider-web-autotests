"""Self-healing Playwright helpers with fallback selector chain."""

import logging
from typing import Any

from playwright.sync_api import Page, expect as playwright_expect

logger = logging.getLogger("playwright_healer")

SELECTOR_PRIORITY = [
    "data-testid",
    "aria-label",
    "text",
    "css",
    "xpath",
]

DEFAULT_TIMEOUT = 5000


def _try_selectors(page: Page, selectors: list[str], timeout: int = DEFAULT_TIMEOUT) -> tuple[Any, str]:
    """Try each selector in order, return (element, used_selector)."""
    last_error: Exception | None = None

    if isinstance(selectors, str):
        selectors = [selectors]

    for sel in selectors:
        try:
            element = page.locator(sel).first
            element.wait_for(state="attached", timeout=timeout)
            return element, sel
        except Exception as e:
            logger.warning(
                "Selector '%s' failed, falling back: %s",
                sel, str(e)[:100],
            )
            last_error = e

    msg = f"All selectors failed: {selectors}"
    if last_error:
        raise RuntimeError(msg) from last_error
    raise RuntimeError(msg)


def healing_click(page: Page, selectors: list[str] | str, timeout: int = DEFAULT_TIMEOUT, **kwargs: Any) -> None:
    """Click element using fallback selector chain."""
    element, used = _try_selectors(page, selectors, timeout)
    if used != (selectors[0] if isinstance(selectors, list) else selectors):
        logger.warning("Healing: clicked via fallback selector '%s'", used)
    element.click(**kwargs)


def healing_fill(page: Page, selectors: list[str] | str, value: str, timeout: int = DEFAULT_TIMEOUT, **kwargs: Any) -> None:
    """Fill input using fallback selector chain."""
    element, used = _try_selectors(page, selectors, timeout)
    if used != (selectors[0] if isinstance(selectors, list) else selectors):
        logger.warning("Healing: filled via fallback selector '%s'", used)
    element.fill(value, **kwargs)


def healing_get_text(page: Page, selectors: list[str] | str, timeout: int = DEFAULT_TIMEOUT) -> str:
    """Get text content using fallback selector chain."""
    element, used = _try_selectors(page, selectors, timeout)
    if used != (selectors[0] if isinstance(selectors, list) else selectors):
        logger.warning("Healing: got text via fallback selector '%s'", used)
    return element.text_content() or ""


def healing_is_visible(page: Page, selectors: list[str] | str, timeout: int = DEFAULT_TIMEOUT) -> bool:
    """Check if element is visible using fallback selector chain."""
    try:
        element, used = _try_selectors(page, selectors, timeout)
        if used != (selectors[0] if isinstance(selectors, list) else selectors):
            logger.warning("Healing: checked visibility via fallback selector '%s'", used)
        return element.is_visible()
    except RuntimeError:
        return False


def healing_wait_for(page: Page, selectors: list[str] | str, state: str = "visible", timeout: int = DEFAULT_TIMEOUT) -> None:
    """Wait for element state using fallback selector chain."""
    _, used = _try_selectors(page, selectors, timeout)
    if used != (selectors[0] if isinstance(selectors, list) else selectors):
        logger.warning("Healing: waited via fallback selector '%s'", used)
