"""Fail-closed selection of the single user-actionable Playwright locator."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator


class ActionableLocatorError(AssertionError):
    """Base error for an interaction that cannot be proved safe."""


class ActionableLocatorAmbiguity(ActionableLocatorError):
    """More than one candidate can receive the requested user action."""


class ActionableLocatorBlocked(ActionableLocatorError):
    """No candidate can receive the requested user action."""


_PERCEPTIBILITY_SCRIPT = """
element => {
    const rect = element.getBoundingClientRect();
    let opacity = 1;
    let node = element;
    let pointerEventsAllowed = true;
    let rendered = true;
    while (node instanceof Element) {
        const style = window.getComputedStyle(node);
        opacity *= Number.parseFloat(style.opacity || "1");
        pointerEventsAllowed = pointerEventsAllowed && style.pointerEvents !== "none";
        rendered = rendered
            && style.display !== "none"
            && style.visibility !== "hidden"
            && style.visibility !== "collapse";
        node = node.parentElement;
    }

    const left = Math.max(0, rect.left);
    const top = Math.max(0, rect.top);
    const right = Math.min(window.innerWidth, rect.right);
    const bottom = Math.min(window.innerHeight, rect.bottom);
    const intersectsViewport = right > left && bottom > top;
    const x = intersectsViewport ? left + (right - left) / 2 : -1;
    const y = intersectsViewport ? top + (bottom - top) / 2 : -1;
    const hit = intersectsViewport ? document.elementFromPoint(x, y) : null;
    const receivesPointer = Boolean(
        hit && (hit === element || element.contains(hit))
    );

    return {
        opacity,
        rendered,
        pointerEventsAllowed,
        intersectsViewport,
        receivesPointer,
        rect: {
            x: rect.x,
            y: rect.y,
            width: rect.width,
            height: rect.height,
        },
        hitTag: hit ? hit.tagName : null,
        hitId: hit ? hit.id : null,
        hitClass: hit ? String(hit.className || "") : null,
        hitItemId: hit
            ? hit.closest("#item_parent")?.getAttribute("data-id") || null
            : null,
    };
}
"""


def _candidate_diagnostics(candidate: Locator, index: int) -> dict[str, Any]:
    diagnostics: dict[str, Any] = {"index": index}
    try:
        diagnostics.update(candidate.evaluate(_PERCEPTIBILITY_SCRIPT))
    except PlaywrightError as error:
        diagnostics["evaluation_error"] = str(error)
        return diagnostics

    diagnostics["perceptible"] = bool(
        diagnostics["rendered"]
        and diagnostics["pointerEventsAllowed"]
        and diagnostics["opacity"] > 0.01
        and diagnostics["rect"]["width"] > 0
        and diagnostics["rect"]["height"] > 0
    )
    return diagnostics


def _actionable_candidates(
    candidates: Locator,
    *,
    timeout: int,
) -> tuple[list[Locator], list[dict[str, Any]]]:
    actionable: list[Locator] = []
    diagnostics: list[dict[str, Any]] = []
    for index in range(candidates.count()):
        candidate = candidates.nth(index)
        item = _candidate_diagnostics(candidate, index)
        if item.get("perceptible"):
            try:
                candidate.click(trial=True, timeout=timeout)
                item["trial"] = "passed"
                actionable.append(candidate)
            except PlaywrightError as error:
                item["trial"] = "blocked"
                item["trial_error"] = str(error)
        diagnostics.append(item)
    return actionable, diagnostics


def resolve_actionable(
    candidates: Locator,
    *,
    timeout: int = 1_500,
    recovery: Callable[[], object] | None = None,
    description: str = "locator",
) -> Locator:
    """Return exactly one perceptible and trial-clickable candidate.

    Recovery is invoked at most once and only when no candidate is actionable.
    Ambiguity is never resolved by order, size, coordinates or ``force=True``.
    """

    recovery_count = 0
    while True:
        try:
            candidates.first.wait_for(state="attached", timeout=timeout)
        except PlaywrightError:
            pass
        actionable, diagnostics = _actionable_candidates(candidates, timeout=timeout)
        if len(actionable) == 1:
            return actionable[0]
        if len(actionable) > 1:
            raise ActionableLocatorAmbiguity(
                f"{description}: {len(actionable)} actionable candidates; "
                f"diagnostics={json.dumps(diagnostics, ensure_ascii=False)}"
            )
        if recovery is not None and recovery_count == 0:
            recovery_count = 1
            recovery()
            continue
        suffix = f" после {recovery_count} recovery" if recovery is not None else ""
        raise ActionableLocatorBlocked(
            f"{description}: Actionable candidate не найден{suffix}; "
            f"diagnostics={json.dumps(diagnostics, ensure_ascii=False)}"
        )
