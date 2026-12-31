"""Unit-контракты слоя AI-качества: без сети и без LLM."""

from __future__ import annotations

import json

import pytest

from utils.ai_quality import Scorecard, evaluate_invariants
from utils.ai_quality.judge import power_mean

pytestmark = [pytest.mark.framework]

THRESHOLDS = {
    "word_limit_tolerance": 0.5,
    "language_min_ratio": 0.6,
    "entities_min_ratio": 0.8,
    "compression_ratio": {"min": 0.15, "max": 0.85},
    "rewrite_length_ratio": {"min": 0.4, "max": 2.0},
}


def _check(checks, name):
    return next(check for check in checks if check.name == name)


def test_empty_result_fails_non_empty_invariant():
    checks = evaluate_invariants(["non_empty"], "   ", thresholds=THRESHOLDS)
    assert not _check(checks, "non_empty").ok


def test_word_limit_allows_declared_tolerance():
    checks = evaluate_invariants(["word_limit"], "слово " * 130, thresholds=THRESHOLDS, max_words=100)
    assert _check(checks, "word_limit").ok


def test_word_limit_rejects_gross_overflow():
    checks = evaluate_invariants(["word_limit"], "слово " * 400, thresholds=THRESHOLDS, max_words=100)
    assert not _check(checks, "word_limit").ok


def test_entities_preserved_rejects_lost_numbers():
    source = "Выручка выросла на 42% и достигла 17 млн рублей."
    checks = evaluate_invariants(
        ["entities_preserved"], "Выручка выросла.", source=source, thresholds=THRESHOLDS
    )
    assert not _check(checks, "entities_preserved").ok


def test_unknown_invariant_is_an_error():
    with pytest.raises(ValueError):
        evaluate_invariants(["no_such_check"], "текст", thresholds=THRESHOLDS)


def test_power_mean_endpoints():
    scores = [1.0, 0.9, 0.7, 0.0]
    assert 0.6 < power_mean(scores, 0.5) < 0.7
    assert power_mean(scores, 0.1) < 0.2
    assert power_mean(scores, 1.0) > 0.9


def test_scorecard_writes_json(tmp_path):
    card = Scorecard(tmp_path / "scorecard.json")
    card.record("rewrite", "case-1", [{"name": "non_empty", "ok": True, "detail": ""}])
    path = card.write()
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["schema_version"] == 1
    assert document["summary"]["cases"] == 1
    assert document["summary"]["passed"] == 1
