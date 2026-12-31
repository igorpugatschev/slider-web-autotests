"""Качество сокращения: текст короче, числа и факты сохранены (промпт 730)."""

from __future__ import annotations

import pytest

from utils.ai_quality.dataset import cases_for

pytestmark = [pytest.mark.ai, pytest.mark.ai_quality, pytest.mark.layer_api]

CASES = cases_for("shorten")


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_shortened_text_keeps_entities(run_ai_case, case):
    record, text = run_ai_case("shorten", case)
    failed = [check for check in record.checks if not check["ok"]]
    assert not failed, f"{case['id']}: {failed}; ответ: {text[:300]}"
