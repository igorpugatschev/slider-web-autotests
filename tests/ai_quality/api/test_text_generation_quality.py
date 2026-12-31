"""Качество генерации текста по запросу (продуктовый промпт 740)."""

from __future__ import annotations

import pytest

from utils.ai_quality.dataset import cases_for

pytestmark = [pytest.mark.ai, pytest.mark.ai_quality, pytest.mark.layer_api]

CASES = cases_for("text_generation")


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_generated_text_meets_invariants(run_ai_case, case):
    record, text = run_ai_case("text_generation", case)
    failed = [check for check in record.checks if not check["ok"]]
    assert not failed, f"{case['id']}: {failed}; ответ: {text[:300]}"
