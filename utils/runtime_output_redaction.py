"""Единая очистка чувствительных значений в pytest и Allure evidence."""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterable

import allure
import pytest
from allure_commons import hookimpl as allure_hookimpl
from allure_commons import plugin_manager as allure_plugin_manager


REDACTED = "<redacted>"
_SENSITIVE_NAME = re.compile(
    r"(?:authorization|cookie|credential|password|secret|token)", re.IGNORECASE
)
_SYNTHETIC_CANARY = re.compile(r"\b(?:BR|SYNTHETIC)_SECRET_MARKER_[A-Z0-9_]+\b")
_BEARER = re.compile(r"(?i)(\bBearer\s+)[^\s,;]+")
_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)(\b(?:authorization|cookie|password|access_token|refresh_token|token|secret)\b"
    r"\s*[:=]\s*)(?:['\"]?)[^\s,;}\]]+"
)
_HEADER_LINE = re.compile(
    r"^(?P<line_prefix>[ \t]*(?:(?:E|[-*>|+])[ \t]+)?)"
    r"(?P<name>[!#$%&'*+.^_`|~0-9A-Za-z-]+)"
    r"(?P<separator>[ \t]*:[ \t]*)(?P<value>.*)$",
    re.IGNORECASE,
)
_CONTINUATION_LINE = re.compile(
    r"^(?P<line_prefix>[ \t]*(?:(?:E|[-*>|+])[ \t]+)?[ \t]+)"
    r"(?P<value>\S.*)$"
)
_SENSITIVE_HEADER_NAMES = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "private-token",
        "x-api-key",
        "x-auth-token",
        "x-access-token",
        "x-csrf-token",
        "x-xsrf-token",
    }
)
_SENSITIVE_HEADER_SUFFIXES = (
    "-authorization",
    "-token",
    "-secret",
    "-credential",
    "-api-key",
    "-csrf-token",
    "-xsrf-token",
)
_TEXT_SUFFIXES = {".csv", ".html", ".json", ".log", ".md", ".txt", ".xml", ".yaml", ".yml"}
_CURRENT_SENSITIVE_VALUES: ContextVar[frozenset[str]] = ContextVar(
    "runtime_output_sensitive_values", default=frozenset()
)
_ALLURE_PLUGIN_NAME = "slider-runtime-output-redaction"
_CONFIG_OWNERSHIP = pytest.StashKey[dict[str, Any]]()


def register_runtime_sensitive_values(*values: object) -> None:
    """Добавить созданные внутри теста секреты в redaction-контекст текущего node."""
    current = set(_CURRENT_SENSITIVE_VALUES.get())
    current.update(str(value) for value in values if value is not None and value != "")
    _CURRENT_SENSITIVE_VALUES.set(frozenset(current))


def register_runtime_sensitive_mapping_values(value: object) -> None:
    """Зарегистрировать значения token/secret-полей до проверок response shape."""

    def collect(current: object, *, sensitive_parent: bool = False) -> list[object]:
        if isinstance(current, dict):
            collected: list[object] = []
            for key, child in current.items():
                collected.extend(
                    collect(
                        child,
                        sensitive_parent=sensitive_parent
                        or _SENSITIVE_NAME.search(str(key)) is not None,
                    )
                )
            return collected
        if isinstance(current, (list, tuple, set)):
            return [
                item
                for child in current
                for item in collect(child, sensitive_parent=sensitive_parent)
            ]
        return [current] if sensitive_parent else []

    register_runtime_sensitive_values(*collect(value))


def redact_runtime_output(value: str, *, sensitive_values: Iterable[str] = ()) -> str:
    """Скрыть известные fixture values и token-like текстовые формы."""
    redacted = _redact_sensitive_header_lines(value)
    for sensitive_value in sorted(
        {item for item in sensitive_values if item}, key=len, reverse=True
    ):
        redacted = redacted.replace(sensitive_value, REDACTED)
    redacted = _SYNTHETIC_CANARY.sub(REDACTED, redacted)
    redacted = _BEARER.sub(r"\1<redacted>", redacted)
    return _SENSITIVE_ASSIGNMENT.sub(r"\1<redacted>", redacted)


def _redact_sensitive_header_lines(value: str) -> str:
    """Заменить значение чувствительного HTTP-заголовка целиком."""
    redacted_lines: list[str] = []
    sensitive_header_open = False
    for line in value.splitlines(keepends=True):
        if line.endswith("\r\n"):
            body, line_ending = line[:-2], "\r\n"
        elif line.endswith(("\n", "\r")):
            body, line_ending = line[:-1], line[-1]
        else:
            body, line_ending = line, ""

        match = _HEADER_LINE.fullmatch(body)
        if match is not None:
            name = match.group("name").lower()
            sensitive_header_open = (
                name in _SENSITIVE_HEADER_NAMES
                or name.endswith(_SENSITIVE_HEADER_SUFFIXES)
            )
            if sensitive_header_open:
                redacted_lines.append(
                    f'{match.group("line_prefix")}{match.group("name")}'
                    f'{match.group("separator")}{REDACTED}{line_ending}'
                )
            else:
                redacted_lines.append(line)
            continue

        continuation = _CONTINUATION_LINE.fullmatch(body)
        if sensitive_header_open and continuation is not None:
            redacted_lines.append(
                f'{continuation.group("line_prefix")}{REDACTED}{line_ending}'
            )
            continue

        sensitive_header_open = False
        redacted_lines.append(line)
    return "".join(redacted_lines)


def redact_attachment_body(
    body: Any,
    *,
    sensitive_values: Iterable[str] = (),
    textual: bool = True,
    structured_json: bool = False,
) -> Any:
    """Очистить текстовые/JSON attachments, не преобразуя бинарные данные."""
    if isinstance(body, str):
        if structured_json:
            try:
                parsed = json.loads(body)
            except (TypeError, ValueError):
                pass
            else:
                return json.dumps(
                    _sanitize_json_attachment_value(parsed, sensitive_values),
                    ensure_ascii=False,
                )
        return redact_runtime_output(body, sensitive_values=sensitive_values)
    if isinstance(body, bytes) and textual:
        decoded = body.decode("utf-8", errors="replace")
        return redact_attachment_body(
            decoded,
            sensitive_values=sensitive_values,
            structured_json=structured_json,
        ).encode("utf-8")
    if isinstance(body, (dict, list, tuple)):
        return json.dumps(
            _sanitize_json_attachment_value(body, sensitive_values),
            ensure_ascii=False,
            default=str,
        )
    return body


def _sanitize_json_attachment_value(
    value: Any, sensitive_values: Iterable[str]
) -> Any:
    if isinstance(value, str):
        return redact_runtime_output(value, sensitive_values=sensitive_values)
    if isinstance(value, dict):
        return {
            key: _sanitize_json_attachment_value(child, sensitive_values)
            for key, child in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [
            _sanitize_json_attachment_value(child, sensitive_values)
            for child in value
        ]
    return value


def _sensitive_fixture_values(item: pytest.Item) -> set[str]:
    values: set[str] = set()
    funcargs = getattr(item, "funcargs", {})
    for name, value in funcargs.items():
        if _SENSITIVE_NAME.search(name):
            values.add(str(value))
    return values


def _sensitive_callspec_values(item: pytest.Item) -> set[str]:
    values: set[str] = set()
    callspec = getattr(item, "callspec", None)
    params = getattr(callspec, "params", {})
    for name, value in params.items():
        if _SENSITIVE_NAME.search(name):
            values.add(str(value))
    return values


def _sanitize_allure_model(
    value: Any,
    sensitive_values: frozenset[str],
    *,
    field_name: str | None = None,
    seen: set[int] | None = None,
) -> Any:
    if isinstance(value, str):
        if field_name in {"source", "uuid"}:
            return value
        return redact_runtime_output(value, sensitive_values=sensitive_values)
    if value is None or isinstance(value, (bool, int, float, bytes)):
        return value
    seen = seen or set()
    if id(value) in seen:
        return value
    seen.add(id(value))
    if isinstance(value, list):
        for index, child in enumerate(value):
            value[index] = _sanitize_allure_model(
                child, sensitive_values, seen=seen
            )
        return value
    if isinstance(value, tuple):
        return tuple(
            _sanitize_allure_model(child, sensitive_values, seen=seen)
            for child in value
        )
    if isinstance(value, dict):
        for key, child in value.items():
            value[key] = _sanitize_allure_model(
                child,
                sensitive_values,
                field_name=str(key),
                seen=seen,
            )
        return value
    for name, child in vars(value).items():
        setattr(
            value,
            name,
            _sanitize_allure_model(
                child,
                sensitive_values,
                field_name=name,
                seen=seen,
            ),
        )
    return value


class _AllureModelSanitizer:
    @allure_hookimpl(tryfirst=True)
    def report_result(self, result: Any) -> None:
        _sanitize_allure_model(result, _CURRENT_SENSITIVE_VALUES.get())

    @allure_hookimpl(tryfirst=True)
    def report_container(self, container: Any) -> None:
        _sanitize_allure_model(container, _CURRENT_SENSITIVE_VALUES.get())


_ALLURE_MODEL_SANITIZER = _AllureModelSanitizer()


def _redact_exception(call: pytest.CallInfo, sensitive_values: set[str]) -> None:
    if not call.excinfo:
        return
    exception = call.excinfo.value
    exception.args = tuple(
        redact_runtime_output(str(argument), sensitive_values=sensitive_values)
        for argument in exception.args
    )
    for attribute in ("_message", "_stack"):
        current = getattr(exception, attribute, None)
        if isinstance(current, str):
            setattr(
                exception,
                attribute,
                redact_runtime_output(
                    current, sensitive_values=sensitive_values
                ),
            )
    # Некоторые исключения используют изменяемые публичные поля вместо
    # свойств Playwright, основанных на _message/_stack.
    for attribute in ("message", "stack"):
        current = vars(exception).get(attribute)
        if isinstance(current, str):
            setattr(
                exception,
                attribute,
                redact_runtime_output(
                    current, sensitive_values=sensitive_values
                ),
            )


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item):
    """Keep sensitive callspec ownership available through setup/call/teardown."""
    token = _CURRENT_SENSITIVE_VALUES.set(
        frozenset(_sensitive_callspec_values(item))
    )
    try:
        yield
    finally:
        _CURRENT_SENSITIVE_VALUES.reset(token)


@pytest.hookimpl(hookwrapper=True)
def pytest_fixture_setup(fixturedef, request):
    """Register a sensitive fixture result without changing the fixture value."""
    outcome = yield
    if _SENSITIVE_NAME.search(fixturedef.argname) and outcome.excinfo is None:
        fixture_value = outcome.get_result()
        current = set(_CURRENT_SENSITIVE_VALUES.get())
        current.add(str(fixture_value))
        _CURRENT_SENSITIVE_VALUES.set(frozenset(current))


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_call(item: pytest.Item):
    """Expose exact sensitive fixture values while the test creates attachments."""
    values = set(_CURRENT_SENSITIVE_VALUES.get())
    values.update(_sensitive_fixture_values(item))
    token = _CURRENT_SENSITIVE_VALUES.set(frozenset(values))
    try:
        yield
    finally:
        registered_during_call = _CURRENT_SENSITIVE_VALUES.get()
        _CURRENT_SENSITIVE_VALUES.reset(token)
        _CURRENT_SENSITIVE_VALUES.set(registered_during_call)


@pytest.hookimpl(hookwrapper=True, trylast=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    """Очищать failure channels до возобновления внешнего Allure wrapper."""
    outcome = yield
    report = outcome.get_result()
    sensitive_values = set(_CURRENT_SENSITIVE_VALUES.get())
    sensitive_values.update(_sensitive_fixture_values(item))
    _redact_exception(call, sensitive_values)
    if isinstance(report.longrepr, tuple):
        # JUnit ожидает (path, lineno, reason), а не строковое представление.
        path, lineno, reason = report.longrepr
        report.longrepr = (
            redact_runtime_output(path, sensitive_values=sensitive_values),
            lineno,
            redact_runtime_output(reason, sensitive_values=sensitive_values),
        )
    elif report.longrepr:
        report.longrepr = redact_runtime_output(
            str(report.longrepr), sensitive_values=sensitive_values
        )
    report.sections = [
        (name, redact_runtime_output(content, sensitive_values=sensitive_values))
        for name, content in report.sections
    ]


def pytest_configure(config: pytest.Config) -> None:
    """Поставить единый redaction boundary перед записью Allure attachments."""
    ownership: dict[str, Any] = {
        "plugin": False,
        "wrapper": None,
        "original_attach": None,
    }
    config.stash[_CONFIG_OWNERSHIP] = ownership
    if not allure_plugin_manager.is_registered(_ALLURE_MODEL_SANITIZER):
        allure_plugin_manager.register(
            _ALLURE_MODEL_SANITIZER, name=_ALLURE_PLUGIN_NAME
        )
        ownership["plugin"] = True
    current_attach = allure.attach
    if getattr(current_attach, "_slider_redaction_enabled", False):
        return

    original_file = current_attach.file

    def redacted_attach(body: Any, *args: Any, **kwargs: Any) -> Any:
        attachment_type = kwargs.get("attachment_type")
        if attachment_type is None and len(args) > 1:
            attachment_type = args[1]
        mime_type = getattr(attachment_type, "mime_type", "text/plain")
        textual = mime_type.startswith("text/") or mime_type in {
            "application/json",
            "application/xml",
            "application/yaml",
        }
        sanitized = redact_attachment_body(
            body,
            sensitive_values=_CURRENT_SENSITIVE_VALUES.get(),
            textual=textual,
            structured_json=mime_type == "application/json",
        )
        return current_attach(sanitized, *args, **kwargs)

    def redacted_file(source: str, *args: Any, **kwargs: Any) -> Any:
        path = Path(source)
        if path.suffix.lower() in _TEXT_SUFFIXES:
            body = redact_runtime_output(
                path.read_text(encoding="utf-8", errors="replace"),
                sensitive_values=_CURRENT_SENSITIVE_VALUES.get(),
            )
            return current_attach(body, *args, **kwargs)
        return original_file(source, *args, **kwargs)

    redacted_attach.file = redacted_file  # type: ignore[attr-defined]
    redacted_attach._slider_redaction_enabled = True  # type: ignore[attr-defined]
    redacted_attach._slider_original_attach = current_attach  # type: ignore[attr-defined]
    allure.attach = redacted_attach
    ownership["wrapper"] = redacted_attach
    ownership["original_attach"] = current_attach


def pytest_unconfigure(config: pytest.Config) -> None:
    """Safely remove the process-global Allure boundary between pytest sessions."""
    ownership = config.stash.get(_CONFIG_OWNERSHIP, None)
    if ownership is None:
        return
    owned_wrapper = ownership["wrapper"]
    if owned_wrapper is not None and allure.attach is owned_wrapper:
        allure.attach = ownership["original_attach"]
    if ownership["plugin"] and allure_plugin_manager.is_registered(
        _ALLURE_MODEL_SANITIZER
    ):
        allure_plugin_manager.unregister(_ALLURE_MODEL_SANITIZER)
