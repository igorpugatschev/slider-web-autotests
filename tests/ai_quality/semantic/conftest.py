"""Гейт rubric-судьи: каждый вердикт — платный вызов модели."""

from __future__ import annotations

import pytest

from utils.ai_quality.gating import ai_semantic_enabled, semantic_skip_reason


@pytest.fixture(autouse=True)
def _require_semantic_opt_in() -> None:
    if not ai_semantic_enabled():
        pytest.skip(semantic_skip_reason())
