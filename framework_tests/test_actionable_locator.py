"""Regression contracts for task-neutral actionable UI resolution."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

from tests.ui.helpers.actionable_locator import (
    ActionableLocatorAmbiguity,
    ActionableLocatorBlocked,
    resolve_actionable,
)


pytestmark = pytest.mark.stage_delta


def test_resolve_actionable_waits_for_async_candidate_mount(page: Page) -> None:
    """Break caught: resolver snapshots count before an async UI mount."""
    page.set_content("<main id='root'></main>")
    page.evaluate(
        """() => setTimeout(() => {
            const button = document.createElement("button");
            button.id = "async-action";
            button.textContent = "Открыть";
            document.querySelector("#root").appendChild(button);
        }, 100)"""
    )

    resolved = resolve_actionable(page.locator("#async-action"), timeout=1_000)

    assert resolved.get_attribute("id") == "async-action"


def test_resolve_actionable_chooses_perceptible_responsive_control(page: Page) -> None:
    """Break caught: opacity-hidden responsive duplicate is selected as if visible."""
    page.set_content(
        """
        <button class="templates" style="opacity: 0">Мои шаблоны</button>
        <button class="templates">Мои шаблоны</button>
        """
    )

    resolved = resolve_actionable(page.locator(".templates"))

    assert resolved.evaluate("element => element.style.opacity") == ""


def test_resolve_actionable_defers_offscreen_scroll_to_playwright(page: Page) -> None:
    """Break caught: custom pre-filter rejects a control Playwright can click."""
    page.set_content(
        """
        <div style="height: 1400px"></div>
        <button id="offscreen">Открыть</button>
        """
    )

    resolved = resolve_actionable(page.locator("#offscreen"))

    assert resolved.get_attribute("id") == "offscreen"


def test_resolve_actionable_rejects_two_actionable_candidates(page: Page) -> None:
    """Break caught: ambiguous controls are silently reduced with first()."""
    page.set_content(
        """
        <button class="templates">Мои шаблоны</button>
        <button class="templates">Мои шаблоны</button>
        """
    )

    with pytest.raises(ActionableLocatorAmbiguity, match="2 actionable"):
        resolve_actionable(page.locator(".templates"))


def test_resolve_actionable_uses_one_recovery_for_transient_overlay(page: Page) -> None:
    """Break caught: a transient overlay permanently blocks a valid control."""
    page.set_content(
        """
        <button id="target">Открыть</button>
        <div id="overlay" style="
            position: fixed; inset: 0; z-index: 10; background: white;
        "></div>
        """
    )
    recoveries: list[str] = []

    resolved = resolve_actionable(
        page.locator("#target"),
        recovery=lambda: (
            recoveries.append("overlay-removed"),
            page.locator("#overlay").evaluate("element => element.remove()"),
        ),
    )

    assert resolved.get_attribute("id") == "target"
    assert recoveries == ["overlay-removed"]


def test_resolve_actionable_reports_persistent_interception_after_recovery(
    page: Page,
) -> None:
    """Break caught: retries continue or force-click after the only recovery."""
    page.set_content(
        """
        <button id="target">Открыть</button>
        <div id="overlay" style="
            position: fixed; inset: 0; z-index: 10; background: white;
        "></div>
        """
    )
    recovery_calls: list[str] = []

    with pytest.raises(ActionableLocatorBlocked, match="после 1 recovery"):
        resolve_actionable(
            page.locator("#target"),
            recovery=lambda: recovery_calls.append("attempted"),
        )

    assert recovery_calls == ["attempted"]
