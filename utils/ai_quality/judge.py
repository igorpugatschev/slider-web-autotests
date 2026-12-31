"""Semantic judge: rubric-based оценка ответа с детерминированной агрегацией.

Идея TCVA (Temperature-Controlled Verdict Aggregation) перенесена из
eval-ai-library: несколько вердиктов сводятся generalized power mean,
температура задаёт строгость, доля `none` дополнительно снижает итог.
Реализация своя, без внешней зависимости и без litellm.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from utils.ai_quality.catalog import load_rubric, load_thresholds
from utils.ai_quality.gateway import AIGateway

JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)
VERDICT_RE = re.compile(r"\"verdict\"\s*:\s*\"(fully|mostly|partial|minor|none)\"")
EPSILON = 1e-9


@dataclass(frozen=True)
class JudgeResult:
    """Один вердикт судьи."""

    verdict: str
    score: float
    reason: str
    raw: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "score": self.score,
            "reason": self.reason,
        }


@dataclass
class AggregatedScore:
    """Сводная оценка по нескольким вердиктам."""

    score: float
    verdicts: list[str] = field(default_factory=list)
    none_fraction: float = 0.0
    temperature: float = 0.3

    def as_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "verdicts": self.verdicts,
            "none_fraction": self.none_fraction,
            "temperature": self.temperature,
        }


def power_mean(scores: Iterable[float], temperature: float) -> float:
    """Generalized power mean: t=0.1 → около минимума, t=1.0 → около максимума."""

    values = [max(float(value), EPSILON) for value in scores]
    if not values:
        return 0.0
    temperature = min(max(temperature, 0.1), 1.0)
    power = -8.0 + 22.5 * (temperature - 0.1)
    if abs(power) < EPSILON:
        return sum(values) / len(values)
    return (sum(value**power for value in values) / len(values)) ** (1.0 / power)


def aggregate(
    scores: Iterable[float],
    *,
    verdicts: Iterable[str] = (),
    temperature: float = 0.3,
) -> AggregatedScore:
    """Свести вердикты с штрафом за `none` (аналог score_agg)."""

    values = [float(value) for value in scores]
    verdict_list = list(verdicts)
    if not values:
        return AggregatedScore(score=0.0, temperature=temperature)
    none_fraction = (
        sum(1 for verdict in verdict_list if verdict == "none") / len(verdict_list)
        if verdict_list
        else 0.0
    )
    alpha = (1.5 - temperature) * min(1.0, (len(values) - 1) / 4)
    penalty = (1.0 - none_fraction) ** alpha
    return AggregatedScore(
        score=round(power_mean(values, temperature) * penalty, 4),
        verdicts=verdict_list,
        none_fraction=none_fraction,
        temperature=temperature,
    )


class Judge:
    """Судья по rubric-файлу из `config/ai_quality/rubrics`."""

    def __init__(self, gateway: AIGateway, thresholds: dict[str, Any] | None = None):
        self._gateway = gateway
        self._thresholds = thresholds or load_thresholds()
        self._scale = self._thresholds["judge"].get("scale", {})

    def score(self, rubric_name: str, payload: str | dict[str, Any]) -> JudgeResult:
        """Оценить ответ и вернуть вердикт; JSON парсится терпимо."""

        rubric = load_rubric(rubric_name)
        if isinstance(payload, dict):
            data = json.dumps(payload, ensure_ascii=False, indent=2)
        else:
            data = payload
        raw = self._gateway.complete_text(f"Материалы для оценки:\n{data}", system=rubric)
        return self.parse(raw)

    def parse(self, raw: str) -> JudgeResult:
        """Извлечь вердикт из ответа модели, не падая на markdown-обёртке."""

        document = self._loads(raw)
        verdict = str(document.get("verdict", "")).strip().lower()
        if verdict not in self._scale:
            verdict_match = VERDICT_RE.search(raw)
            verdict = verdict_match.group(1) if verdict_match else "none"
        score = document.get("score")
        if not isinstance(score, (int, float)):
            score = self._scale.get(verdict, 0.0)
        return JudgeResult(
            verdict=verdict,
            score=round(min(max(float(score), 0.0), 1.0), 4),
            reason=str(document.get("reason", ""))[:300],
            raw=raw[:1000],
        )

    @staticmethod
    def _loads(raw: str) -> dict[str, Any]:
        text = raw.strip()
        if text.startswith("```"):
            text = text.strip("`")
            text = text.split("\n", 1)[-1] if "\n" in text else text
        match = JSON_BLOCK_RE.search(text)
        if not match:
            return {}
        try:
            document = json.loads(match.group(0))
        except ValueError:
            return {}
        return document if isinstance(document, dict) else {}
