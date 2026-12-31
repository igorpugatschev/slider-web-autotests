"""Качество перевода: целевой язык и построчный формат (промпт 705)."""

from __future__ import annotations

import pytest

from utils.ai_quality.dataset import cases_for

pytestmark = [pytest.mark.ai, pytest.mark.ai_quality, pytest.mark.layer_api]

CASES = cases_for("translation")


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_translation_matches_target_language_and_line_count(run_ai_case, case):
    record, text = run_ai_case("translation", case)
    failed = [check for check in record.checks if not check["ok"]]
    assert not failed, f"{case['id']}: {failed}; ответ: {text[:300]}"
