"""Semantic-оценка ответов по рубрикам (advisory, opt-in).

Детерминированные инварианты остаются blocking; здесь итог идёт в scorecard
как advisory-запись и сравнивается с порогом `min_score`.
"""

from __future__ import annotations

import pytest

from utils.ai_quality import Judge, load_capabilities
from utils.ai_quality.dataset import cases_for

pytestmark = [pytest.mark.ai, pytest.mark.ai_quality, pytest.mark.layer_api]

CAPABILITIES = ("text_generation", "rewrite", "shorten", "translation")


def _cases():
    selected = []
    for capability in CAPABILITIES:
        cases = cases_for(capability)
        if cases:
            selected.append(pytest.param(capability, cases[0], id=f"{capability}-{cases[0]['id']}"))
    return selected


@pytest.mark.parametrize("capability, case", _cases())
def test_answer_matches_rubric(run_ai_case, ai_gateway, ai_thresholds, ai_scorecard, capability, case):
    spec = load_capabilities()[capability]
    assert spec.rubric, f"для {capability} не задана рубрика"

    record, text = run_ai_case(capability, case)
    payload = {
        "prompt": case.get("topic") or case.get("source", ""),
        "source": case.get("source", ""),
        "result": text,
    }
    verdict = Judge(ai_gateway, ai_thresholds).score(spec.rubric, payload)
    ai_scorecard.record(
        capability,
        f"rubric-{case['id']}",
        [],
        judge=verdict.as_dict(),
        blocking=False,
    )

    min_score = float(ai_thresholds["judge"]["min_score"][capability])
    assert verdict.score >= min_score, (
        f"{case['id']}: {verdict.verdict} ({verdict.score}) < {min_score}: {verdict.reason}"
    )
