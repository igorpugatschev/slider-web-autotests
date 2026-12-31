"""Качество рерайта: смысл сохраняется, формулировка меняется (промпт 720)."""

from __future__ import annotations

import pytest

from utils.ai_quality.dataset import cases_for

pytestmark = [pytest.mark.ai, pytest.mark.ai_quality, pytest.mark.layer_api]

CASES = cases_for("rewrite")


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_rewrite_preserves_language_and_changes_wording(run_ai_case, case):
    record, text = run_ai_case("rewrite", case)
    failed = [check for check in record.checks if not check["ok"]]
    assert not failed, f"{case['id']}: {failed}; ответ: {text[:300]}"
