"""Независимые отметки матрицы: начатый шаг переживает остановку процесса."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
import os
from pathlib import Path
from time import monotonic_ns, time_ns
from uuid import uuid4

_scenario = ContextVar("browser_scenario", default="pytest")


class _MatrixLog(logging.Handler):
    """Одна строка на событие, даже если процесс прервётся внутри шага."""

    def emit(self, record):
        ledger = os.getenv("SLIDER_MATRIX_LEDGER")
        if not ledger:
            return
        path = Path(ledger).with_name("lifecycle.jsonl")
        with path.open("a", encoding="utf-8") as stream:
            stream.write(record.getMessage() + "\n")


logger = logging.getLogger("slider.qa.steps")
logger.setLevel(logging.INFO)
logger.addHandler(_MatrixLog())


def _log(event, level=logging.INFO):
    logger.log(level, json.dumps(event, ensure_ascii=False))


def _finish(event, start, actual):
    event.update(ended_ms=time_ns() // 1_000_000, duration_ms=(monotonic_ns() - start) // 1_000_000)
    if isinstance(actual, (int, float)):
        event["actual"] = actual
    _log(event, logging.ERROR if event["status"] == "failed" else logging.INFO)


@contextmanager
def phase(name, scenario=None, *, nodeid=None, expected=None):
    """Имена шагов задаёт тест. Не передавать тексты документов и ответы API."""
    start = monotonic_ns()
    event = {
        "id": uuid4().hex, "browser": os.getenv("SLIDER_MATRIX_BROWSER", "local"),
        "nodeid": nodeid or os.getenv("PYTEST_CURRENT_TEST", "").rpartition(" (")[0],
        "scenario": scenario or _scenario.get(), "phase": name,
        "started_ms": time_ns() // 1_000_000, "status": "started",
    }
    if isinstance(expected, (int, float)):
        event["expected"] = expected
    _log(event)
    values = {}
    try:
        yield values
    except BaseException as exc:
        error = type(exc).__name__
        event.update(status="skipped" if error in {"Skipped", "XFailed"} else "failed", error_type=error)
        raise
    else:
        event["status"] = "completed"
    finally:
        _finish(event, start, values.get("actual"))


def close_resource(resource, name):
    with phase(name):
        resource.close()


def scenario_page(stack, browser, kind, context_args, auth_state):
    """Контекст закрывается раньше браузера, в том числе при ошибке проверки."""
    token = _scenario.set(kind)
    stack.callback(_scenario.reset, token)
    stack.callback(close_resource, browser, "browser_close")
    context = browser.new_context(**context_args, storage_state=auth_state)
    stack.callback(close_resource, context, "context_close")
    return context.new_page()


def lifecycle_summary(root):
    events = {}
    for path in (*root.glob("*/lifecycle.jsonl"), *root.glob("*/batch-*/lifecycle.jsonl")):
        browser, *batches = path.parent.relative_to(root).parts
        for line in path.read_bytes().splitlines():
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                # Watchdog мог прервать запись последней строки.
                continue
            if event["status"] == "started":
                event["status"] = "unfinished"
            events[event["id"]] = dict(event, browser=browser, batch=next(iter(batches), None))
    return sorted(events.values(), key=lambda event: event["started_ms"])
