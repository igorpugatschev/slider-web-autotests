"""Гейт генерации: вызовы продуктовых AI-маршрутов расходуют токены стенда."""

from __future__ import annotations

import pytest

from utils.ai_quality.gating import ai_generation_enabled, generation_skip_reason


@pytest.fixture(autouse=True)
def _require_ai_quality_opt_in() -> None:
    if not ai_generation_enabled():
        pytest.skip(generation_skip_reason())
