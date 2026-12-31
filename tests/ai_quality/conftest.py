"""Общие фикстуры слоя оценки AI-качества.

Слой вызывает продуктовые маршруты Slider AI теми же настройками, что и
Editor, и не обращается к провайдерам GigaChat/YandexGPT/RouterAI напрямую.
"""

from __future__ import annotations

import os

import pytest

from config.settings import BASE_URL, TEST_ENV
from utils.ai_quality import AIGateway, Scorecard, evaluate_invariants, load_capabilities, load_thresholds
from utils.ai_quality.prompts import build_payload


@pytest.fixture(scope="session")
def ai_thresholds() -> dict:
    """Пороги инвариантов и настройки judge из `config/ai_quality`."""

    return load_thresholds()


@pytest.fixture(scope="session")
def ai_scorecard():
    """Накопитель результатов прогона; пишется один раз в `.reports/ai-quality`."""

    card = Scorecard(
        environment={
            "test_env": TEST_ENV,
            "base_url": os.environ.get("AI_QUALITY_BASE_URL", BASE_URL),
            "ai_backend": os.environ.get("AI_QUALITY_BACKEND", "dev.example.internal AI proxy"),
        }
    )
    yield card
    card.write()


@pytest.fixture(scope="session")
def ai_gateway(api_client, auth_token) -> AIGateway:
    """Транспорт к `/ai/v4/gigachat` и `/api-llm/v1/chat/completions`."""

    return AIGateway(api_client, f"{auth_token}")


@pytest.fixture
def run_ai_case(ai_gateway, ai_thresholds, ai_scorecard):
    """Выполнить один кейс golden set и записать результат в scorecard."""

    def run(capability: str, case: dict) -> tuple:
        spec = load_capabilities()[capability]
        user, system = build_payload(capability, case)
        text = ai_gateway.generate_raw(
            user,
            system=system,
            max_tokens=int(case.get("max_tokens", 512)),
        )
        checks = evaluate_invariants(
            spec.invariants,
            text,
            source=case.get("source"),
            prompt=case.get("topic"),
            thresholds=ai_thresholds,
            target_language=case.get("target_language"),
            expected_lines=case.get("expected_lines"),
            max_words=case.get("max_words"),
        )
        record = ai_scorecard.record(capability, case["id"], checks, blocking=spec.blocking)
        return record, text

    return run
