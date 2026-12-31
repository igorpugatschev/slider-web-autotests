"""Отдельный слой оценки качества AI-функций Slider AI.

Слой отвечает на вопрос «насколько хорош ответ продукта», а не «дошёл ли
запрос до провайдера». Детерминированные инварианты — blocking, rubric-судья —
отдельный opt-in прогон.
"""

from utils.ai_quality.capture import (
    capture_delta,
    decode_entry_prompt,
    entry_flags,
    function_name,
    is_ai_url,
    read_llm_entries,
    render_messages,
    response_text,
    summarize_capture,
    wait_for_llm_entries,
    write_capture_artifact,
)
from utils.ai_quality.catalog import (
    AIConfigError,
    Capability,
    load_capabilities,
    load_rubric,
    load_thresholds,
)
from utils.ai_quality.gateway import AIGateway, AIGatewayError, encode_prompt
from utils.ai_quality.gating import (
    ai_capture_enabled,
    ai_generation_enabled,
    ai_semantic_enabled,
    capture_skip_reason,
    generation_skip_reason,
    semantic_skip_reason,
)
from utils.ai_quality.invariants import Check, evaluate_invariants
from utils.ai_quality.judge import AggregatedScore, Judge, JudgeResult, aggregate
from utils.ai_quality.network_capture import AINetworkCapture, NetworkCall, capture_ai_network
from utils.ai_quality.scorecard import CaseRecord, Scorecard

__all__ = [
    "AIConfigError",
    "AIGateway",
    "AIGatewayError",
    "AINetworkCapture",
    "AggregatedScore",
    "Capability",
    "CaseRecord",
    "Check",
    "Judge",
    "JudgeResult",
    "NetworkCall",
    "Scorecard",
    "aggregate",
    "ai_capture_enabled",
    "ai_generation_enabled",
    "ai_semantic_enabled",
    "capture_skip_reason",
    "capture_ai_network",
    "capture_delta",
    "decode_entry_prompt",
    "encode_prompt",
    "entry_flags",
    "evaluate_invariants",
    "function_name",
    "generation_skip_reason",
    "is_ai_url",
    "load_capabilities",
    "load_rubric",
    "load_thresholds",
    "read_llm_entries",
    "render_messages",
    "response_text",
    "semantic_skip_reason",
    "summarize_capture",
    "wait_for_llm_entries",
    "write_capture_artifact",
]
