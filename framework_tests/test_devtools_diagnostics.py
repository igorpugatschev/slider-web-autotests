"""Unit tests for DevTools diagnostics helpers.

These tests do not launch a browser. Browser/CDP integration is covered by UI
tests because Chromium may require non-sandbox execution on macOS.
"""

import builtins
import hashlib
import json
from pathlib import Path

import utils.devtools_diagnostics as devtools_diagnostics
from utils.devtools_diagnostics import (
    ConsoleEvent,
    DevToolsDiagnostics,
    SENSITIVE_HEADER_NAMES,
    dataclass_list_to_dicts,
    parse_console_event,
    parse_exception_event,
    parse_loading_failed_event,
    parse_response_event,
    redact_headers,
    redact_url,
    safe_node_id,
    write_json,
)


def test_safe_node_id_replaces_path_unsafe_characters():
    nodeid = "tests/ui/test_public_smoke.py::test_public_catalog_pages_load[/plans]"
    expected_hash = hashlib.sha256(nodeid.encode("utf-8")).hexdigest()[:10]

    assert (
        safe_node_id(nodeid)
        == f"tests_ui_test_public_smoke.py__test_public_catalog_pages_load__plans_{expected_hash}"
    )


def test_safe_node_id_adds_hash_suffix_for_short_collision_pair():
    first = "tests/a.py::test[x/y]"
    second = "tests/a.py::test[x:y]"

    first_safe = safe_node_id(first)
    second_safe = safe_node_id(second)

    assert first_safe.startswith("tests_a.py__test_x_y_")
    assert second_safe.startswith("tests_a.py__test_x_y_")
    assert first_safe != second_safe


def test_redact_headers_hides_sensitive_values():
    headers = {
        "Authorization": "Bearer test-token",
        "Cookie": "access_token=secret",
        "content-type": "application/json",
        "x-custom": "visible",
    }

    redacted = redact_headers(headers)

    assert redacted["Authorization"] == "<redacted>"
    assert redacted["Cookie"] == "<redacted>"
    assert redacted["content-type"] == "application/json"
    assert redacted["x-custom"] == "visible"
    assert "authorization" in SENSITIVE_HEADER_NAMES


def test_redact_headers_hides_private_and_proxy_tokens_without_renaming_keys():
    headers = {
        "PRIVATE-TOKEN": "private-secret",
        "Proxy-Authorization": "Basic proxy-secret",
        "x-request-id": "trace-1",
    }

    redacted = redact_headers(headers)

    assert redacted["PRIVATE-TOKEN"] == "<redacted>"
    assert redacted["Proxy-Authorization"] == "<redacted>"
    assert redacted["x-request-id"] == "trace-1"


def test_redact_url_masks_known_token_query_params():
    url = "https://staging.example.internal/callback?token=abc&code=oauth-code&state=ok"

    assert redact_url(url) == "https://staging.example.internal/callback?token=%3Credacted%3E&code=%3Credacted%3E&state=ok"


def test_redact_url_masks_api_key_variants_and_private_token():
    url = (
        "https://staging.example.internal/api?"
        "api_key=abc&apikey=def&private_token=ghi&safe=ok"
    )

    redacted = redact_url(url)

    assert "api_key=%3Credacted%3E" in redacted
    assert "apikey=%3Credacted%3E" in redacted
    assert "private_token=%3Credacted%3E" in redacted
    assert "safe=ok" in redacted
    assert "abc" not in redacted
    assert "def" not in redacted
    assert "ghi" not in redacted


def test_redact_url_does_not_keep_userinfo_secrets():
    url = "https://u:p" + "@staging.example.internal/path?state=ok"

    redacted = redact_url(url)

    assert "u:p" not in redacted
    assert "staging.example.internal" in redacted
    assert "state=ok" in redacted
    assert "<redacted>" in redacted or "%3Credacted%3E" in redacted


def test_redact_url_masks_fragment_secret_params():
    url = "https://staging.example.internal/cb#access_token=abc&state=ok"

    redacted = redact_url(url)

    assert "abc" not in redacted
    assert "access_token=%3Credacted%3E" in redacted
    assert "state=ok" in redacted


def test_safe_node_id_adds_hash_suffix_for_long_nodeids_to_avoid_collisions():
    prefix = "tests/ui/test_public_smoke.py::test_public_catalog_pages_load[" + ("same/" * 50)
    first = prefix + "first]"
    second = prefix + "second]"

    first_safe = safe_node_id(first)
    second_safe = safe_node_id(second)

    assert first_safe != second_safe
    assert len(first_safe) <= 180
    assert len(second_safe) <= 180


def test_dataclass_list_to_dicts_serializes_console_events_with_asdict():
    event = ConsoleEvent(
        timestamp=1.5,
        level="error",
        text="boom",
        url="https://staging.example.internal/console",
    )

    assert dataclass_list_to_dicts([event]) == [
        {
            "timestamp": 1.5,
            "level": "error",
            "text": "boom",
            "url": "https://staging.example.internal/console",
            "line": None,
            "column": None,
        }
    ]


def test_write_json_creates_parent_directory(tmp_path: Path):
    target = tmp_path / "nested" / "proof.json"

    write_json(target, {"status": "PASS", "message": "проверка"})

    assert target.exists()
    assert '"status": "PASS"' in target.read_text(encoding="utf-8")
    assert "проверка" in target.read_text(encoding="utf-8")


def test_parse_console_event_redacts_url_and_keeps_stack_location():
    event = {
        "type": "error",
        "args": [{"type": "string", "value": "boom"}],
        "stackTrace": {
            "callFrames": [
                {
                    "url": "https://staging.example.internal/app.js?token=abc",
                    "lineNumber": 10,
                    "columnNumber": 2,
                }
            ]
        },
    }

    parsed = parse_console_event(event)

    assert parsed.level == "error"
    assert parsed.text == "boom"
    assert parsed.url == "https://staging.example.internal/app.js?token=%3Credacted%3E"
    assert parsed.line == 10
    assert parsed.column == 2


def test_parse_response_event_extracts_status_and_method():
    event = {
        "requestId": "1",
        "response": {
            "url": "https://staging.example.internal/api/v1/user",
            "status": 200,
            "mimeType": "application/json",
            "requestHeaders": {"Authorization": "Bearer secret"},
        },
    }

    parsed = parse_response_event(event)

    assert parsed.event == "responseReceived"
    assert parsed.request_id == "1"
    assert parsed.status == 200
    assert parsed.url == "https://staging.example.internal/api/v1/user"


def test_parse_loading_failed_event_extracts_failure_reason():
    event = {
        "requestId": "2",
        "errorText": "net::ERR_FAILED",
        "blockedReason": "mixed-content",
    }

    parsed = parse_loading_failed_event(event)

    assert parsed.event == "loadingFailed"
    assert parsed.request_id == "2"
    assert parsed.error_text == "net::ERR_FAILED"
    assert parsed.blocked_reason == "mixed-content"


def test_parse_exception_event_extracts_description_and_stack():
    event = {
        "exceptionDetails": {
            "text": "Uncaught",
            "url": "https://staging.example.internal/app.js",
            "lineNumber": 5,
            "columnNumber": 7,
            "exception": {"description": "Error: failure"},
            "stackTrace": {
                "callFrames": [
                    {
                        "functionName": "fn",
                        "url": "https://staging.example.internal/app.js",
                    }
                ]
            },
        }
    }

    parsed = parse_exception_event(event)

    assert parsed.text == "Error: failure"
    assert parsed.url == "https://staging.example.internal/app.js"
    assert parsed.line == 5
    assert parsed.column == 7
    assert parsed.stack == ["fn @ https://staging.example.internal/app.js"]


def test_constructor_uses_injected_session_and_start_enables_domains(tmp_path: Path):
    class PageWithoutContext:
        @property
        def context(self):
            raise AssertionError("start must not create a new CDP session")

    class FakeSession:
        def __init__(self):
            self.sent = []
            self.handlers = {}

        def send(self, method, params=None):
            self.sent.append((method, params))
            return {}

        def on(self, event_name, handler):
            self.handlers[event_name] = handler

    session = FakeSession()
    diagnostics = DevToolsDiagnostics(
        PageWithoutContext(),
        session,
        tmp_path,
        enabled=True,
    )

    diagnostics.start()
    diagnostics.start()

    assert diagnostics.page.__class__ is PageWithoutContext
    assert diagnostics.session is session
    assert diagnostics.output_dir == tmp_path
    assert diagnostics.enabled is True
    assert diagnostics._started is True
    assert session.sent == [
        ("Runtime.enable", None),
        ("Network.enable", None),
        ("Performance.enable", None),
    ]
    assert set(session.handlers) == {
        "Runtime.consoleAPICalled",
        "Runtime.exceptionThrown",
        "Network.responseReceived",
        "Network.loadingFailed",
    }


def test_event_callbacks_append_to_public_collections(tmp_path: Path):
    diagnostics = DevToolsDiagnostics(object(), object(), tmp_path)

    diagnostics._on_console({"type": "warning", "args": [{"value": "heads up"}]})
    diagnostics._on_exception({"exceptionDetails": {"text": "Uncaught"}})
    diagnostics._on_response(
        {
            "requestId": "1",
            "response": {"url": "https://staging.example.internal/api", "status": 204},
        }
    )
    diagnostics._on_loading_failed({"requestId": "2", "errorText": "net::ERR_FAILED"})

    assert diagnostics.console_events[0].text == "heads up"
    assert diagnostics.exceptions[0].text == "Uncaught"
    assert diagnostics.network_events[0].event == "responseReceived"
    assert diagnostics.network_events[1].event == "loadingFailed"


def test_start_returns_without_subscribing_when_disabled(tmp_path: Path):
    class FakeSession:
        def send(self, method, params=None):
            raise AssertionError("disabled diagnostics must not enable CDP domains")

        def on(self, event_name, handler):
            raise AssertionError("disabled diagnostics must not subscribe")

    diagnostics = DevToolsDiagnostics(object(), FakeSession(), tmp_path, enabled=False)

    diagnostics.start()

    assert diagnostics._started is False


def test_capture_metrics_ignores_invalid_values_and_keeps_numbers(tmp_path: Path):
    class FakeSession:
        def send(self, method, params=None):
            assert method == "Performance.getMetrics"
            return {
                "metrics": [
                    {"name": "Timestamp", "value": 1},
                    {"name": "Nodes", "value": 2.5},
                    {"name": "BadNone", "value": None},
                    {"name": "BadString", "value": "3"},
                    {"name": "MissingValue"},
                ]
            }

    diagnostics = DevToolsDiagnostics(object(), FakeSession(), tmp_path)

    diagnostics.capture_metrics()

    assert diagnostics.metrics[0].metrics == {
        "Timestamp": 1.0,
        "Nodes": 2.5,
    }


def test_capture_mhtml_writes_snapshot_to_path(tmp_path: Path):
    class FakeSession:
        def send(self, method, params=None):
            assert method == "Page.captureSnapshot"
            assert params == {"format": "mhtml"}
            return {"data": "MIME-Version: 1.0\n"}

    diagnostics = DevToolsDiagnostics(object(), FakeSession(), tmp_path)
    target = tmp_path / "page.mhtml"

    result = diagnostics.capture_mhtml(target)

    assert result == target
    assert target.read_text(encoding="utf-8") == "MIME-Version: 1.0\n"


def test_attach_to_allure_returns_without_error_when_allure_is_missing(
    monkeypatch,
    tmp_path: Path,
):
    original_import = builtins.__import__

    def import_without_allure(name, *args, **kwargs):
        if name == "allure":
            raise ImportError("allure is not installed")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_allure)

    devtools_diagnostics.attach_to_allure(tmp_path / "console.json")


def test_write_proof_attaches_created_files_to_allure(monkeypatch, tmp_path: Path):
    class FakeSession:
        def send(self, method, params=None):
            if method == "Performance.getMetrics":
                return {"metrics": []}
            if method == "Page.captureSnapshot":
                return {"data": "MIME-Version: 1.0\n"}
            raise AssertionError(f"unexpected method: {method}")

    class FakePage:
        def screenshot(self, **kwargs):
            Path(kwargs["path"]).write_bytes(b"png")

    attached = []

    def fake_attach(path: Path, name: str | None = None) -> None:
        attached.append((path.name, name))

    monkeypatch.setattr(devtools_diagnostics, "attach_to_allure", fake_attach)
    diagnostics = DevToolsDiagnostics(FakePage(), FakeSession(), tmp_path)

    diagnostics.write_proof(screenshot=True, mhtml=True)

    assert attached == [
        ("console.json", "DevTools console.json"),
        ("exceptions.json", "DevTools exceptions.json"),
        ("metrics.json", "DevTools metrics.json"),
        ("network.json", "DevTools network.json"),
        ("page.mhtml", "DevTools page.mhtml"),
        ("screenshot.png", "DevTools screenshot.png"),
    ]


def test_write_proof_records_best_effort_artifact_errors(tmp_path: Path):
    class FakeSession:
        def send(self, method, params=None):
            return {"metrics": []}

    class FailingPage:
        def screenshot(self, **kwargs):
            raise RuntimeError("screenshot unavailable")

    diagnostics = DevToolsDiagnostics(FailingPage(), FakeSession(), tmp_path)

    proof_dir = diagnostics.write_proof(screenshot=True, mhtml=False)

    errors = json.loads(
        (tmp_path / "diagnostics_errors.json").read_text(encoding="utf-8")
    )
    assert proof_dir == tmp_path
    assert errors == [
        {
            "step": "capture_screenshot",
            "error": "screenshot unavailable",
        }
    ]
    assert (tmp_path / "console.json").exists()


def test_write_proof_does_not_raise_if_output_dir_creation_fails(
    monkeypatch,
    tmp_path: Path,
):
    def fail_mkdir(self, *args, **kwargs):
        raise PermissionError("cannot create directory")

    monkeypatch.setattr(Path, "mkdir", fail_mkdir)
    output_dir = tmp_path / "blocked"
    diagnostics = DevToolsDiagnostics(object(), object(), output_dir)

    proof_dir = diagnostics.write_proof(screenshot=False, mhtml=False)

    assert proof_dir == output_dir
