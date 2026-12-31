"""Контракты захвата AI-обменов без браузера и сети."""

from __future__ import annotations

import json

import pytest

from utils.ai_quality.capture import (
    capture_delta,
    entry_flags,
    function_name,
    is_ai_url,
    llm_log_status,
    prompt_payload,
    read_llm_entries,
    render_messages,
    response_text,
    summarize_capture,
    write_capture_artifact,
)
from utils.ai_quality.network_capture import NetworkCall


@pytest.mark.parametrize(
    "url",
    [
        "https://staging.example.internal/ai/v1/llm",
        "https://staging.example.internal/ai/v4/gigachat",
        "https://staging.example.internal/api-llm/v1/chat/completions",
        "https://staging.example.internal/websearch/api/v2/responses_api",
        "https://ai.slider-ai.ru/api/SliderLlama/completion",
        "https://staging.example.internal/api/v2/yandex_art/generate",
    ],
)
def test_ai_url_markers_cover_product_routes(url: str) -> None:
    assert is_ai_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://staging.example.internal/dashboard/edit_pres?presentation_id=1",
        "https://staging.example.internal/static/ai/logo.svg",
        "https://staging.example.internal/api/rest_presentation",
    ],
)
def test_non_ai_urls_are_ignored(url: str) -> None:
    assert not is_ai_url(url)


def _entry(**overrides) -> dict:
    base = {
        "n": 1,
        "ts": 1_700_000_000_000,
        "ms": 1200,
        "status": 200,
        "model": "GigaChat",
        "inTokens": 120,
        "outTokens": 80,
        "body": {"model": "GigaChat", "max_tokens": 512, "user": "привет"},
        "response": {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": "ответ", "role": "assistant"},
                }
            ]
        },
    }
    base.update(overrides)
    return base


def test_entry_flags_detect_transport_error() -> None:
    assert entry_flags(_entry(status=500))["error"] is True
    assert entry_flags(_entry(status=200))["error"] is False


def test_entry_flags_detect_max_tokens_by_finish_reason() -> None:
    entry = _entry(
        response={"choices": [{"finish_reason": "length", "message": {"content": "обрыв"}}]}
    )
    assert entry_flags(entry)["max_tokens"] is True


def test_entry_flags_detect_max_tokens_by_usage() -> None:
    entry = _entry(body={"max_tokens": 100, "user": "x"}, outTokens=100)
    assert entry_flags(entry)["max_tokens"] is True


def test_function_name_resolves_request_and_response_forms() -> None:
    assert function_name(_entry(body={"function_call": "rewrite_text"})) == "rewrite_text"
    assert (
        function_name(_entry(body={"function_call": {"name": "proofread_slide_text"}}))
        == "proofread_slide_text"
    )
    response = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {"function": {"name": "fill_template_text_blocks", "arguments": "{}"}}
                    ]
                }
            }
        ]
    }
    assert function_name(_entry(response=response)) == "fill_template_text_blocks"
    assert function_name(_entry()) is None


def test_prompt_payload_wraps_plain_text_and_keeps_hash_lists() -> None:
    assert prompt_payload(_entry(body={"user": "привет"})) == {
        "user": [[10001, ["привет"]]]
    }
    hashed = [[740, [100, "тема"]]]
    assert prompt_payload(_entry(body={"user": hashed, "system": [[742, []]]})) == {
        "user": hashed,
        "system": [[742, []]],
    }
    assert prompt_payload(_entry(body={"messages": [{"content": "x"}]})) == {}


def test_render_messages_includes_system_user_and_message_text() -> None:
    entry = _entry(
        body={
            "system": "ты редактор",
            "user": "сократи",
            "messages": [{"role": "user", "content": [{"text": "часть"}]}],
        }
    )
    rendered = render_messages(entry)
    assert "ты редактор" in rendered
    assert "сократи" in rendered
    assert "часть" in rendered


def test_response_text_includes_tool_call_arguments() -> None:
    entry = _entry(
        response={
            "choices": [
                {
                    "finish_reason": "function_call",
                    "message": {
                        "content": "",
                        "function_call": {"name": "mark_visual_slide_text", "arguments": '{"a":1}'},
                    },
                }
            ]
        }
    )
    text = response_text(entry)
    assert "mark_visual_slide_text" in text
    assert '{"a":1}' in text


def test_capture_delta_returns_only_new_entries_sorted() -> None:
    before = [_entry(n=1), _entry(n=2)]
    after = [_entry(n=3), _entry(n=1), _entry(n=4)]
    assert [item["n"] for item in capture_delta(before, after)] == [3, 4]


def test_summarize_capture_separates_kinds_and_counts_problems() -> None:
    entries = [
        _entry(n=1),
        _entry(n=2, kind="websearch", inTokens=0, outTokens=0),
        _entry(n=3, kind="imagegen", status=500),
    ]
    summary = summarize_capture(entries)
    assert summary["exchanges"] == 3
    assert summary["kinds"] == {"llm": 1, "websearch": 1, "imagegen": 1}
    assert summary["errors"] == 1
    assert summary["in_tokens"] == 240


def test_capture_artifact_is_written_with_bounded_payload(tmp_path) -> None:
    entry = _entry(body={"user": "x" * 50})
    target = write_capture_artifact(
        [entry],
        [NetworkCall(url="https://ai.slider-ai.ru/api", method="POST", status=200, started_at=1.0).as_dict()],
        environment={"test_env": "stage"},
        path=tmp_path / "capture.json",
    )
    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["schema_version"] == 1
    assert document["environment"] == {"test_env": "stage"}
    assert document["summary"]["exchanges"] == 1
    assert document["network_summary"]["calls"] == 1
    assert document["entries"][0]["body"]["user"] == "x" * 50


class _FakePage:
    """Минимальный двойник Playwright-страницы для проверки диагностики лога."""

    def __init__(self, document):
        self._document = document

    def evaluate(self, script, arg):  # noqa: ARG002 - контракт Playwright
        return self._document


def test_llm_log_status_reports_missing_store() -> None:
    page = _FakePage({"available": False, "reason": "entries store missing", "entries": []})
    assert llm_log_status(page) == {
        "available": False,
        "reason": "entries store missing",
        "count": 0,
    }


def test_llm_log_status_counts_available_entries() -> None:
    page = _FakePage({"available": True, "reason": None, "entries": [_entry(n=1), _entry(n=2)]})
    assert llm_log_status(page) == {"available": True, "reason": None, "count": 2}


def test_read_llm_entries_tolerates_unexpected_result() -> None:
    assert read_llm_entries(_FakePage("unexpected")) == []
    assert read_llm_entries(_FakePage({"available": True})) == []
