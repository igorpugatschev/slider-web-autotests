"""Публичные пользовательские действия для reconciliation UI overlay."""

from __future__ import annotations

from playwright.sync_api import Locator, Page, TimeoutError as PlaywrightTimeoutError, expect


def _is_hidden(locator: Locator, *, timeout_ms: int) -> bool:
    try:
        expect(locator).to_be_hidden(timeout=timeout_ms)
    except (AssertionError, PlaywrightTimeoutError):
        return False
    return True


def reconcile_public_overlay(
    page: Page,
    overlay: Locator,
    *,
    next_action: Locator,
    semantic_close: Locator | None = None,
    outside_target: Locator | None = None,
    timeout_ms: int = 2_000,
) -> str:
    """Закрыть overlay разрешённым UI-действием и доказать следующий action."""
    expect(overlay).to_have_count(1)
    expect(next_action).to_have_count(1)

    if _is_hidden(overlay, timeout_ms=timeout_ms):
        method = "already-hidden"
    else:
        page.keyboard.press("Escape")
        method = "escape"
        if not _is_hidden(overlay, timeout_ms=timeout_ms) and semantic_close is not None:
            expect(semantic_close).to_have_count(1)
            semantic_close.click()
            method = "semantic-close"
        if not _is_hidden(overlay, timeout_ms=timeout_ms) and outside_target is not None:
            expect(outside_target).to_have_count(1)
            outside_target.click()
            method = "outside-click"

    expect(overlay).to_be_hidden(timeout=timeout_ms)
    next_action.click(trial=True)
    return method
