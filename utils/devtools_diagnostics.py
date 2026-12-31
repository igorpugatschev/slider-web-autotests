"""Chrome DevTools diagnostics helpers for pytest-playwright UI tests.

The module intentionally has no third-party dependencies beyond Playwright,
which is already part of the project. CDP access is Chromium-specific and is
created by pytest fixtures in tests/ui/conftest.py.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


SENSITIVE_HEADER_NAMES = {
    "authorization",
    "cookie",
    "private-token",
    "proxy-authorization",
    "set-cookie",
    "x-api-key",
    "x-auth-token",
    "x-csrf-token",
}

SENSITIVE_QUERY_PARAMS = {
    "access_token",
    "api_key",
    "apikey",
    "auth_token",
    "code",
    "jwt",
    "password",
    "private_token",
    "refresh_token",
    "secret",
    "token",
}


def safe_node_id(nodeid: str) -> str:
    """Convert pytest nodeid to a filesystem-safe single directory name."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", nodeid)
    safe = safe.strip("_") or "unknown-test"
    suffix = hashlib.sha256(nodeid.encode("utf-8")).hexdigest()[:10]
    prefix = safe[: 180 - len(suffix) - 1].rstrip("_") or "unknown-test"
    return f"{prefix}_{suffix}"


def redact_headers(headers: dict[str, Any] | None) -> dict[str, Any]:
    if not headers:
        return {}
    return {
        name: "<redacted>" if name.lower() in SENSITIVE_HEADER_NAMES else value
        for name, value in headers.items()
    }


def _redact_params(value: str, redact_bare_params: bool = True) -> str:
    if not value:
        return value
    if not redact_bare_params and "=" not in value:
        return value

    query = []
    for name, param_value in parse_qsl(value, keep_blank_values=True):
        if name.lower() in SENSITIVE_QUERY_PARAMS:
            query.append((name, "<redacted>"))
        else:
            query.append((name, param_value))
    return urlencode(query) if query else value


def redact_url(url: str) -> str:
    parts = urlsplit(url)
    netloc = parts.netloc
    if parts.username or parts.password:
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port is not None else ""
        netloc = f"<redacted>@{host}{port}"

    return urlunsplit(
        (
            parts.scheme,
            netloc,
            parts.path,
            _redact_params(parts.query),
            _redact_params(parts.fragment, redact_bare_params=False),
        )
    )


@dataclass(slots=True)
class ConsoleEvent:
    timestamp: float
    level: str
    text: str
    url: str | None = None
    line: int | None = None
    column: int | None = None


@dataclass(slots=True)
class RuntimeException:
    timestamp: float
    text: str
    url: str | None = None
    line: int | None = None
    column: int | None = None
    stack: list[str] = field(default_factory=list)


@dataclass(slots=True)
class NetworkEvent:
    timestamp: float
    event: str
    request_id: str
    url: str
    method: str | None = None
    status: int | None = None
    mime_type: str | None = None
    error_text: str | None = None
    blocked_reason: str | None = None


@dataclass(slots=True)
class MetricsSnapshot:
    timestamp: float
    metrics: dict[str, float]


def _now() -> float:
    return time.time()


def _first_call_frame(stack_trace: dict[str, Any] | None) -> dict[str, Any]:
    if not stack_trace:
        return {}
    frames = stack_trace.get("callFrames") or []
    if not frames:
        return {}
    first = frames[0]
    return first if isinstance(first, dict) else {}


def _stringify_console_arg(arg: dict[str, Any]) -> str:
    for key in ("value", "description", "unserializableValue"):
        if key in arg:
            return str(arg[key])
    return str(arg.get("type", ""))


def _stack_lines(stack_trace: dict[str, Any] | None) -> list[str]:
    if not stack_trace:
        return []

    stack: list[str] = []
    for frame in stack_trace.get("callFrames") or []:
        if not isinstance(frame, dict):
            continue
        function_name = frame.get("functionName") or "<anonymous>"
        url = redact_url(str(frame.get("url") or ""))
        stack.append(f"{function_name} @ {url}")
    return stack


def parse_console_event(event: dict[str, Any]) -> ConsoleEvent:
    frame = _first_call_frame(event.get("stackTrace"))
    args = event.get("args") or []
    text = " ".join(
        _stringify_console_arg(arg) for arg in args if isinstance(arg, dict)
    )

    return ConsoleEvent(
        timestamp=_now(),
        level=str(event.get("type") or "log"),
        text=text,
        url=redact_url(str(frame.get("url") or "")) or None,
        line=frame.get("lineNumber"),
        column=frame.get("columnNumber"),
    )


def parse_exception_event(event: dict[str, Any]) -> RuntimeException:
    details = event.get("exceptionDetails") or {}
    exception = details.get("exception") or {}
    text = exception.get("description") or details.get("text") or ""

    return RuntimeException(
        timestamp=_now(),
        text=str(text),
        url=redact_url(str(details.get("url") or "")) or None,
        line=details.get("lineNumber"),
        column=details.get("columnNumber"),
        stack=_stack_lines(details.get("stackTrace")),
    )


def parse_response_event(event: dict[str, Any]) -> NetworkEvent:
    response = event.get("response") or {}
    return NetworkEvent(
        timestamp=_now(),
        event="responseReceived",
        request_id=str(event.get("requestId") or ""),
        url=redact_url(str(response.get("url") or "")),
        status=response.get("status"),
        mime_type=response.get("mimeType"),
    )


def parse_loading_failed_event(event: dict[str, Any]) -> NetworkEvent:
    return NetworkEvent(
        timestamp=_now(),
        event="loadingFailed",
        request_id=str(event.get("requestId") or ""),
        url=redact_url(str(event.get("url") or "")),
        error_text=event.get("errorText"),
        blocked_reason=event.get("blockedReason"),
    )


def attach_to_allure(path: Path, name: str | None = None) -> None:
    try:
        import allure
    except ImportError:
        return

    try:
        suffix = path.suffix.lower()
        if suffix == ".png":
            attachment_type = allure.attachment_type.PNG
        elif suffix == ".json":
            attachment_type = allure.attachment_type.JSON
        else:
            attachment_type = allure.attachment_type.TEXT

        allure.attach.file(
            str(path),
            name=name or path.name,
            attachment_type=attachment_type,
        )
    except Exception:  # noqa: BLE001 - Allure attachments are optional diagnostics.
        return


class DevToolsDiagnostics:
    """Collect runtime diagnostics from a Chromium CDP session."""

    def __init__(
        self,
        page: Any,
        session: Any,
        output_dir: Path | str,
        enabled: bool = True,
    ) -> None:
        self.page = page
        self.session = session
        self.output_dir = Path(output_dir)
        self.enabled = enabled
        self.console_events: list[ConsoleEvent] = []
        self.exceptions: list[RuntimeException] = []
        self.network_events: list[NetworkEvent] = []
        self.metrics: list[MetricsSnapshot] = []
        self._started = False

    def start(self) -> None:
        if not self.enabled or self._started:
            return

        self.session.send("Runtime.enable")
        self.session.send("Network.enable")
        self.session.send("Performance.enable")
        self.session.on("Runtime.consoleAPICalled", self._on_console)
        self.session.on("Runtime.exceptionThrown", self._on_exception)
        self.session.on("Network.responseReceived", self._on_response)
        self.session.on("Network.loadingFailed", self._on_loading_failed)
        self._started = True

    def _on_console(self, event: dict[str, Any]) -> None:
        self.console_events.append(parse_console_event(event))

    def _on_exception(self, event: dict[str, Any]) -> None:
        self.exceptions.append(parse_exception_event(event))

    def _on_response(self, event: dict[str, Any]) -> None:
        self.network_events.append(parse_response_event(event))

    def _on_loading_failed(self, event: dict[str, Any]) -> None:
        self.network_events.append(parse_loading_failed_event(event))

    def capture_metrics(self) -> None:
        if not self.enabled:
            return

        result = self.session.send("Performance.getMetrics")
        metrics: dict[str, float] = {}
        for item in result.get("metrics", []):
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            value = item.get("value")
            if (
                name is None
                or not isinstance(value, (int, float))
                or isinstance(value, bool)
            ):
                continue
            metrics[str(name)] = float(value)
        self.metrics.append(MetricsSnapshot(timestamp=_now(), metrics=metrics))

    def capture_mhtml(self, path: Path) -> Path:
        result = self.session.send("Page.captureSnapshot", {"format": "mhtml"})
        path.write_text(str(result.get("data") or ""), encoding="utf-8")
        return path

    def write_proof(self, screenshot: bool = True, mhtml: bool = True) -> Path:
        errors: list[dict[str, str]] = []
        self._best_effort(
            "create_output_dir",
            lambda: self.output_dir.mkdir(parents=True, exist_ok=True),
            errors,
        )

        self._best_effort("capture_metrics", self.capture_metrics, errors)
        self._best_effort(
            "write_console",
            lambda: write_json(
                self.output_dir / "console.json",
                dataclass_list_to_dicts(self.console_events),
            ),
            errors,
        )
        self._best_effort(
            "write_exceptions",
            lambda: write_json(
                self.output_dir / "exceptions.json",
                dataclass_list_to_dicts(self.exceptions),
            ),
            errors,
        )
        self._best_effort(
            "write_network",
            lambda: write_json(
                self.output_dir / "network.json",
                dataclass_list_to_dicts(self.network_events),
            ),
            errors,
        )
        self._best_effort(
            "write_metrics",
            lambda: write_json(
                self.output_dir / "metrics.json",
                dataclass_list_to_dicts(self.metrics),
            ),
            errors,
        )

        if mhtml:
            self._best_effort(
                "capture_mhtml",
                lambda: self.capture_mhtml(self.output_dir / "page.mhtml"),
                errors,
            )
        if screenshot:
            self._best_effort("capture_screenshot", self._write_screenshot, errors)
        if errors:
            self._best_effort(
                "write_diagnostics_errors",
                lambda: write_json(self.output_dir / "diagnostics_errors.json", errors),
                [],
            )
        try:
            for path in sorted(self.output_dir.glob("*")):
                if path.is_file():
                    attach_to_allure(path, name=f"DevTools {path.name}")
        except Exception:  # noqa: BLE001 - optional attachments must not break proof writing.
            pass
        return self.output_dir

    def _write_screenshot(self) -> None:
        self.page.screenshot(path=str(self.output_dir / "screenshot.png"), full_page=True)

    @staticmethod
    def _best_effort(
        step: str,
        action: Any,
        errors: list[dict[str, str]],
    ) -> None:
        try:
            action()
        except Exception as exc:  # noqa: BLE001 - diagnostics must not mask tests.
            errors.append({"step": step, "error": str(exc)})


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def dataclass_list_to_dicts(items: list[Any]) -> list[dict[str, Any]]:
    return [asdict(item) for item in items]
