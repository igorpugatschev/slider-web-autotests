"""Правила запуска слоя AI-качества по окружениям.

Захват реальных обменов ничего не добавляет к продуктовому сценарию: он
читает уже выполненные запросы. Поэтому на stage он входит в штатный гейт.
Генерация через продуктовые маршруты и rubric-судья остаются явным opt-in:
они расходуют токены стенда независимо от проверяемого сценария.
"""

from __future__ import annotations

import os

STAGE_ENV = "stage"

CAPTURE_OPT_IN = "RUN_AI_QUALITY_TESTS"
GENERATION_OPT_IN = "RUN_AI_QUALITY_TESTS"
SEMANTIC_OPT_IN = "RUN_AI_QUALITY_SEMANTIC_TESTS"


def _enabled(name: str) -> bool:
    return os.getenv(name) == "1"


def test_env() -> str:
    """Целевое окружение без импорта `config.settings` (по умолчанию stage)."""

    return os.getenv("TEST_ENV", STAGE_ENV).lower()


def ai_capture_enabled() -> bool:
    """Захват реальных обменов: stage-гейт по умолчанию, иначе явный флаг."""

    return _enabled(CAPTURE_OPT_IN) or test_env() == STAGE_ENV


def ai_generation_enabled() -> bool:
    """Вызовы продуктовых AI-маршрутов только по явному разрешению."""

    return _enabled(GENERATION_OPT_IN)


def ai_semantic_enabled() -> bool:
    """Rubric-судья только по отдельному разрешению."""

    return _enabled(SEMANTIC_OPT_IN)


def capture_skip_reason() -> str:
    return (
        "Захват AI-обменов входит в stage-гейт; для другого окружения "
        f"включите {CAPTURE_OPT_IN}=1"
    )


def generation_skip_reason() -> str:
    return (
        "AI quality: генерация расходует токены стенда, "
        f"включите {GENERATION_OPT_IN}=1"
    )


def semantic_skip_reason() -> str:
    return (
        "AI quality semantic: судья расходует токены стенда, "
        f"включите {SEMANTIC_OPT_IN}=1"
    )
