"""Shared contracts for lifecycle-layer tests and runner guardrails."""

from __future__ import annotations

from functools import wraps
import inspect
import os
import sys
from typing import Callable, TypeVar, cast


ADVERSARIAL_RUNTIME_SENTINEL_ENV = "SLIDER_TEST_LAYER_ADVERSARIAL_RUNTIME_SENTINEL"
ADVERSARIAL_RUNTIME_SENTINEL_VALUE = "run-test-layer-include-adversarial-v1"
ADVERSARIAL_RUNTIME_SKIP_REASON = (
    "ADVERSARIAL PHYSICAL RUNTIME SENTINEL REQUIRED: "
    "use scripts/run_test_layer.py --include-adversarial"
)

F = TypeVar("F", bound=Callable[..., object])


class ExpectedStageDefect(Exception):
    """Narrow exception for a classified, known stage-only product defect."""


def adversarial_runner_sentinel_env() -> dict[str, str]:
    """Return the internal sentinel that only the layer runner should set."""
    return {ADVERSARIAL_RUNTIME_SENTINEL_ENV: ADVERSARIAL_RUNTIME_SENTINEL_VALUE}


def adversarial_runtime_guard(target: F | None = None) -> F | None:
    """Block adversarial runtime unless the runner passed its physical sentinel.

    Module-level use:
        adversarial_runtime_guard()

    Decorator use for mixed files:
        @adversarial_runtime_guard
        def test_case(): ...
    """
    if target is None:
        _enforce_adversarial_runtime_sentinel()
        return None

    @wraps(target)
    def guarded(*args: object, **kwargs: object) -> object:
        _enforce_adversarial_runtime_sentinel()
        return target(*args, **kwargs)

    return cast(F, guarded)


def _enforce_adversarial_runtime_sentinel() -> None:
    if _is_collect_only():
        return
    if os.environ.get(ADVERSARIAL_RUNTIME_SENTINEL_ENV) == ADVERSARIAL_RUNTIME_SENTINEL_VALUE:
        return
    try:
        import pytest
    except ImportError as error:  # pragma: no cover - pytest is present in test runs.
        raise RuntimeError(ADVERSARIAL_RUNTIME_SKIP_REASON) from error
    pytest.skip(ADVERSARIAL_RUNTIME_SKIP_REASON, allow_module_level=True)


def _is_collect_only() -> bool:
    if any(argument in {"--collect-only", "--co"} for argument in sys.argv[1:]):
        return True

    frame = inspect.currentframe()
    try:
        while frame is not None:
            for candidate_name in ("config", "session", "parent"):
                candidate = frame.f_locals.get(candidate_name)
                if _candidate_is_collect_only(candidate):
                    return True
            frame = frame.f_back
    finally:
        del frame
    return False


def _candidate_is_collect_only(candidate: object) -> bool:
    if candidate is None:
        return False
    config = getattr(candidate, "config", candidate)
    option = getattr(config, "option", None)
    return bool(getattr(option, "collectonly", False))
