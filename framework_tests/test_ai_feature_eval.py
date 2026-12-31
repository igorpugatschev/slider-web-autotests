"""Качество пяти функций: контроль данных, привязки журнала и отчёта."""
import asyncio
from importlib.util import find_spec
import json
from types import SimpleNamespace

import pytest

from utils.ai_quality import feature_capture as capture
from utils.ai_quality.feature_report import CASES, FEATURES, html, inspect_result, load_rows, matches_log, render, result_line
from utils.ai_quality.structure_capture import NetworkMismatch, verify_network


def row(feature, case, text):
    return {"feature": feature, "case": case, "visible": text, "ui_ms": 100,
            "calls": [{"model": "модель", "status": 200, "text": text}]}


def test_concurrent_responses_can_arrive_in_reverse_order_but_not_twice():
    def response(n):
        return SimpleNamespace(status=200, request=SimpleNamespace(post_data_json={}), json=lambda: {"usage": n})
    entries = [{"status": 200, "body": {}, "response": {"usage": n}} for n in (1, 2)]
    verify_network([response(2), response(1)], entries)
    with pytest.raises(NetworkMismatch):
        verify_network([response(2), response(2)], entries)


def test_planning_call_is_not_evidence_of_rendered_slide():
    calls = [{"status": 200, "text": "[function_call:plan_slide_generation_intent] Всё готово"}]
    assert not matches_log("slide", "Всё готово", calls)
    calls.append({"status": 200, "text": "Всё готово"})
    assert matches_log("slide", "Рисунок\nВсё готово", calls)
    assert not matches_log("slide", "Всё готово\nНовый факт", calls)


def test_omitted_negation_and_extra_number_are_independent_signals():
    item = row("translate", "library", "The library received 320 books, including 85 for children. "
               "40 ordered books have arrived on 12 March.")
    flags = inspect_result(item)
    assert flags["target_language"] and flags["log"]
    assert not flags["qualifier"] and not flags["numbers"]


def test_shortening_punctuation_alone_is_not_enough():
    item = row("shorten", "school", CASES["school"].rstrip("."))
    flags = inspect_result(item)
    assert not flags["compression_ratio"] and flags["qualifier"]
    assert "степень сжатия" in result_line(item, flags)


def test_incomplete_or_mixed_series_is_rejected(tmp_path):
    path = tmp_path / "rows.jsonl"
    rows = [row(feature, case, source) for feature in FEATURES for case, source in CASES.items()]
    def save():
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    save()
    assert load_rows([path])[1] == "модель"
    rows[-1]["calls"][0]["model"] = "другая"
    save()
    with pytest.raises(ValueError, match="единая модель"):
        load_rows([path])
    rows.pop()
    save()
    with pytest.raises(ValueError, match="полная серия"):
        load_rows([path])


def test_capture_stops_outside_olddev(monkeypatch):
    monkeypatch.setattr("sys.argv", ["capture", "--case", "school", "--output", "x", "--run-olddev"])
    with pytest.raises(SystemExit):
        capture.arguments(capture.BASE.replace("olddev", "other"))


def test_slide_resume_does_not_repeat_previous_paid_steps(monkeypatch):
    from contextlib import nullcontext
    page = SimpleNamespace(goto=lambda url: None, locator=lambda selector: SimpleNamespace(wait_for=lambda: None))
    monkeypatch.setattr(capture, "disposable", lambda api, token: nullcontext(42))
    monkeypatch.setattr(capture, "collect", lambda page, action: action())
    monkeypatch.setattr(capture, "slide", lambda page, source: "итог")
    assert list(capture.run_case(page, None, None, CASES["park"], True)) == [("slide", "итог")]


def test_failed_submit_removes_observer_without_second_attempt(monkeypatch):
    listeners = []
    page = SimpleNamespace(on=lambda name, handler: listeners.append(handler),
                           remove_listener=lambda name, handler: listeners.remove(handler))
    monkeypatch.setattr(capture, "read_llm_entries", lambda page: [])
    def stop():
        raise RuntimeError("Остановлено")
    with pytest.raises(RuntimeError, match="Остановлено"):
        capture.collect(page, stop)
    assert not listeners


def test_html_escapes_generated_text():
    result = render([row("slide", "park", "<script>alert(7)</script>")], "m", [{"numbers": False}])
    assert "&lt;script&gt;" in result and "<script>" not in result


@pytest.mark.skipif(find_spec("eval_lib") is None, reason="Нужен набор structure-eval")
def test_empty_response_is_a_signal():
    result = asyncio.run(html([row("slide", "park", "")], "m"))
    assert "пустой текст" in result
