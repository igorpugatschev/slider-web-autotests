"""Контракт гейтов слоя AI-качества: что запускается на stage по умолчанию."""

from __future__ import annotations

import pytest

from utils.ai_quality import gating


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "TEST_ENV",
        "RUN_AI_QUALITY_TESTS",
        "RUN_AI_QUALITY_SEMANTIC_TESTS",
    ):
        monkeypatch.delenv(name, raising=False)


def test_stage_runs_capture_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_ENV", "stage")
    assert gating.ai_capture_enabled()
    assert not gating.ai_generation_enabled()
    assert not gating.ai_semantic_enabled()


def test_other_environment_requires_explicit_capture_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_ENV", "prod")
    assert not gating.ai_capture_enabled()
    monkeypatch.setenv("RUN_AI_QUALITY_TESTS", "1")
    assert gating.ai_capture_enabled()
    assert gating.ai_generation_enabled()


def test_dev_environment_does_not_run_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_ENV", "dev")
    assert not gating.ai_capture_enabled()
    assert not gating.ai_generation_enabled()


def test_semantic_judge_has_separate_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_ENV", "stage")
    monkeypatch.setenv("RUN_AI_QUALITY_TESTS", "1")
    assert not gating.ai_semantic_enabled()
    monkeypatch.setenv("RUN_AI_QUALITY_SEMANTIC_TESTS", "1")
    assert gating.ai_semantic_enabled()


def test_skip_reasons_name_the_flag_that_enables_run() -> None:
    assert "RUN_AI_QUALITY_TESTS=1" in gating.generation_skip_reason()
    assert "RUN_AI_QUALITY_SEMANTIC_TESTS=1" in gating.semantic_skip_reason()
    assert "stage" in gating.capture_skip_reason()
