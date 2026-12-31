"""Диагностика должна пережить остановку дочернего процесса матрицы."""
from contextlib import ExitStack
import os
import subprocess
import sys

import pytest

from utils.browser_lifecycle import lifecycle_summary, phase, scenario_page
from utils.concurrent_runs import OwnedResources


def test_interrupted_close_keeps_successful_checks(tmp_path):
    batch = tmp_path / "edge/batch-1"
    batch.mkdir(parents=True)
    result = subprocess.run(
        [sys.executable, "-c", """
import os
from utils.browser_lifecycle import phase
with phase("checks", "shape", expected=45) as value:
    value["actual"] = 45
with phase("browser_close", "shape"):
    os._exit(124)
"""],
        env={**os.environ, "SLIDER_MATRIX_LEDGER": str(batch / "ledger.json")},
        timeout=10,
    )
    assert result.returncode == 124
    with (batch / "lifecycle.jsonl").open("ab") as log:
        log.write(b'{"id":')
    checks, close = lifecycle_summary(tmp_path)
    assert checks["status"] == "completed" and checks["actual"] == checks["expected"] == 45
    assert close["status"] == "unfinished" and close["phase"] == "browser_close"
    assert close["browser"] == "edge" and close["scenario"] == "shape"


def test_failed_check_keeps_measurement_without_exception_text(tmp_path, monkeypatch):
    batch = tmp_path / "chrome"
    batch.mkdir()
    monkeypatch.setenv("SLIDER_MATRIX_LEDGER", str(batch / "ledger.json"))
    with pytest.raises(AssertionError), phase("verify_angle", "text", expected=45) as step:
        step["actual"] = 0
        assert step["actual"] == 45, "private-document-title"
    event, = lifecycle_summary(tmp_path)
    assert (event["status"], event["expected"], event["actual"]) == ("failed", 45, 0)
    assert event["error_type"] == "AssertionError"
    assert "private-document-title" not in (batch / "lifecycle.jsonl").read_text()


def test_context_error_still_closes_browser_and_deletes_document(tmp_path, monkeypatch):
    batch = tmp_path / "chrome/batch-0"
    batch.mkdir(parents=True)
    monkeypatch.setenv("SLIDER_MATRIX_LEDGER", str(batch / "ledger.json"))
    calls = []

    class Context:
        def new_page(self):
            return object()

        def close(self):
            raise RuntimeError("private-message")

    class Browser:
        def new_context(self, **kwargs):
            return Context()

        def close(self):
            calls.append("closed")

    owned = OwnedResources("local")
    owned.created("presentation", 7)
    with pytest.raises(RuntimeError, match="private-message"), ExitStack() as stack:
        stack.callback(owned.cleanup, "presentation", 7, calls.append, scenario="text")
        scenario_page(stack, Browser(), "text", {}, {})
        with phase("persistence_check"):
            assert owned.ids
    assert calls == ["closed", 7]
    events = lifecycle_summary(tmp_path)
    assert [(e["phase"], e["status"]) for e in events] == [
        ("persistence_check", "completed"), ("context_close", "failed"),
        ("browser_close", "completed"), ("cleanup", "completed"),
    ]
    assert events[1]["error_type"] == "RuntimeError"
    assert "private-message" not in (batch / "lifecycle.jsonl").read_text()
