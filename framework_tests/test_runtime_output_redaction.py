from __future__ import annotations

import ast
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import allure
import pytest
from allure_commons import hookimpl as allure_hookimpl
from allure_commons import plugin_manager as allure_plugin_manager
from _pytest._io.saferepr import saferepr
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from models.auth import AuthSuccessResponse
from utils.auth import login_access_token
from utils.runtime_output_redaction import (
    REDACTED,
    _ALLURE_MODEL_SANITIZER,
    _redact_exception,
    redact_runtime_output,
)
from utils.ui_runtime import RedactedSecret


pytest_plugins = ["pytester"]


def test_skip_report_preserves_junit_structure_and_redacts_reason(pytester) -> None:
    from xml.etree import ElementTree

    sentinel = "BR_SECRET_MARKER_SKIP_001"
    pytester.syspathinsert()
    pytester.makeconftest('pytest_plugins = ["utils.runtime_output_redaction"]\n')
    pytester.makepyfile(
        "import pytest\n"
        f"@pytest.mark.skip(reason='ожидание oracle {sentinel}')\n"
        "def test_decorated_skip(): pass\n"
        "def test_runtime_skip():\n"
        f"    pytest.skip('нет внешней зависимости {sentinel}')\n"
    )
    report_path = pytester.path / "results.xml"
    result = pytester.runpytest(
        "-q", "-p", "no:utils.pytest_test_layers", f"--junitxml={report_path}",
    )
    result.assert_outcomes(skipped=2)
    assert result.ret == 0
    xml = report_path.read_text(encoding="utf-8")
    assert sentinel not in xml
    skipped = ElementTree.fromstring(xml).findall(".//skipped")
    assert len(skipped) == 2
    assert all(REDACTED in item.attrib["message"] for item in skipped)


def _load_root_auth_fixture_functions() -> dict:
    """Load only tracked fixture definitions without importing root conftest."""
    source_path = Path(__file__).parents[1] / "tests/conftest.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    fixture_names = {"auth_token", "second_auth_token", "admin_auth_token"}
    definitions = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in fixture_names
    ]
    assert {node.name for node in definitions} == fixture_names
    namespace = {
        "pytest": pytest,
        "allure": allure,
        "AuthSuccessResponse": AuthSuccessResponse,
        "RedactedSecret": RedactedSecret,
        "login_access_token": login_access_token,
        "VALID_CREDENTIALS": {
            "email": "primary" + "@" + "example.test",
            "password": "synthetic-password",  # nosecrets: синтетические данные маскирования
        },
        "SECOND_CREDENTIALS": {
            "email": "second" + "@" + "example.test",
            "password": "synthetic-password",  # nosecrets: синтетические данные маскирования
        },
        "ADMIN_CREDENTIALS": {
            "email": "admin" + "@" + "example.test",
            "password": "synthetic-password",  # nosecrets: синтетические данные маскирования
        },
    }
    module = ast.fix_missing_locations(ast.Module(body=definitions, type_ignores=[]))
    exec(compile(module, str(source_path), "exec"), namespace)
    return namespace


@pytest.fixture
def lifecycle_credential() -> str:
    return "TEST_ONLY_CREDENTIAL_" + "VALUE_7E91"


def test_allure_fixture_serialization_redacts_sensitive_lifecycle_sinks(
    pytester,
    lifecycle_credential,
) -> None:
    sentinel = "TEST_ONLY_CREDENTIAL_" + "VALUE_7E91"
    pytester.syspathinsert()
    allure_dir = pytester.path / "allure-results"
    pytester.makeconftest(
        'pytest_plugins = ["utils.runtime_output_redaction"]\n'
        "import pytest\n"
        "@pytest.fixture\n"
        "def credential_fixture(sensitive_credential):\n"
        "    raise RuntimeError(f'ordinary setup context {sensitive_credential}')\n"
    )
    pytester.makepyfile(
        "import logging\n"
        "import sys\n"
        "import allure\n"
        "import pytest\n"
        f"SENTINEL = {sentinel!r}\n"
        "@pytest.mark.parametrize('sensitive_credential', [SENTINEL])\n"
        "def test_call_failure(sensitive_credential):\n"
        "    print(f'ordinary stdout context {sensitive_credential}')\n"
        "    sys.stderr.write(f'ordinary stderr context {sensitive_credential}\\n')\n"
        "    logging.warning('ordinary log context %s', sensitive_credential)\n"
        "    allure.attach(f'ordinary text context {sensitive_credential}', "
        "name='text-proof', attachment_type=allure.attachment_type.TEXT)\n"
        "    assert False, f'ordinary call context {sensitive_credential}'\n"
        "@pytest.mark.parametrize('sensitive_credential', [SENTINEL])\n"
        "def test_setup_failure(credential_fixture):\n"
        "    raise AssertionError('setup unexpectedly completed')\n"
    )

    result = pytester.runpytest(
        "-q",
        "-p",
        "no:utils.pytest_test_layers",
        f"--alluredir={allure_dir}",
    )

    assert result.ret != 0
    assert allure_plugin_manager.is_registered(_ALLURE_MODEL_SANITIZER)
    assert getattr(allure.attach, "_slider_redaction_enabled", False) is True
    parent_attachments: list[str] = []

    class ParentAttachmentObserver:
        @allure_hookimpl
        def attach_data(self, body, name, attachment_type, extension):
            parent_attachments.append(body)

    observer = ParentAttachmentObserver()
    allure_plugin_manager.register(observer)
    try:
        allure.attach(
            f"ordinary parent context {lifecycle_credential}",
            name="parent-lifecycle-proof",
            attachment_type=allure.attachment_type.TEXT,
        )
    finally:
        allure_plugin_manager.unregister(observer)
    assert lifecycle_credential not in "\n".join(parent_attachments)
    assert any(REDACTED in body for body in parent_attachments)
    result_payloads = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in allure_dir.glob("*-result.json")
    ]
    container_payloads = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in allure_dir.glob("*-container.json")
    ]
    leaked_sinks: list[str] = []
    for index, payload in enumerate(result_payloads):
        if sentinel in json.dumps(payload.get("parameters", []), ensure_ascii=False):
            leaked_sinks.append(f"result[{index}].parameters")
        if sentinel in json.dumps(payload.get("statusDetails", {}), ensure_ascii=False):
            leaked_sinks.append(f"result[{index}].statusDetails")
        for attachment in payload.get("attachments", []):
            source = allure_dir / attachment["source"]
            if attachment.get("name") in {"stdout", "stderr", "log"}:
                if sentinel in source.read_text(encoding="utf-8", errors="replace"):
                    leaked_sinks.append(f"result[{index}].captured.{attachment['name']}")
            if attachment.get("name") == "text-proof":
                if sentinel in source.read_text(encoding="utf-8", errors="replace"):
                    leaked_sinks.append(f"result[{index}].attachment.text-proof")
    for index, payload in enumerate(container_payloads):
        if sentinel in json.dumps(payload, ensure_ascii=False):
            leaked_sinks.append(f"container[{index}]")

    shutil.rmtree(pytester.path)
    assert leaked_sinks == [], f"sensitive lifecycle sinks leaked: {leaked_sinks}"


def test_failure_rendering_redacts_sensitive_fixture_values(pytester) -> None:
    pytester.syspathinsert()
    pytester.makeconftest(
        'pytest_plugins = ["utils.runtime_output_redaction"]\n'
        "import pytest\n"
        "@pytest.fixture\n"
        "def access_token():\n"
        '    return "BR_SECRET_MARKER_FAILURE_001"\n'
    )
    pytester.makepyfile(
        "def test_failure(access_token):\n"
        "    raise RuntimeError(f'Authorization: Bearer {access_token}')\n"
    )

    result = pytester.runpytest("-q", "-p", "no:utils.pytest_test_layers")
    rendered = result.stdout.str() + result.stderr.str()

    assert result.ret != 0
    assert "BR_SECRET_MARKER_FAILURE_001" not in rendered
    assert "Authorization: <redacted>" in rendered


def test_failure_rendering_redacts_values_registered_inside_test(pytester) -> None:
    sentinel_email = "task-account@example.invalid"
    sentinel_password = "SYNTHETIC_SECRET_MARKER_DYNAMIC_PASSWORD_001"
    pytester.syspathinsert()
    pytester.makeconftest('pytest_plugins = ["utils.runtime_output_redaction"]\n')
    pytester.makepyfile(
        "from utils.runtime_output_redaction import register_runtime_sensitive_values\n"
        f"EMAIL = {sentinel_email!r}\n"
        f"PASSWORD = {sentinel_password!r}\n"
        "def test_failure():\n"
        "    credentials = {'email': EMAIL, 'password': PASSWORD}\n"
        "    register_runtime_sensitive_values(EMAIL, PASSWORD)\n"
        "    raise RuntimeError(f'credentials={credentials!r}')\n"
    )

    result = pytester.runpytest(
        "-vv", "--tb=long", "--showlocals", "-p", "no:utils.pytest_test_layers"
    )
    rendered = result.stdout.str() + result.stderr.str()

    assert result.ret != 0
    assert sentinel_email not in rendered
    assert sentinel_password not in rendered
    assert "<redacted>" in rendered


def test_failure_rendering_redacts_unexpected_response_tokens_and_cookies(pytester) -> None:
    sentinel_token = "UNEXPECTED_RUNTIME_TOKEN_001"
    sentinel_refresh = "UNEXPECTED_RUNTIME_REFRESH_001"
    sentinel_cookie = "UNEXPECTED_RUNTIME_COOKIE_001"
    pytester.syspathinsert()
    pytester.makeconftest('pytest_plugins = ["utils.runtime_output_redaction"]\n')
    pytester.makepyfile(
        "from utils.runtime_output_redaction import (\n"
        "    register_runtime_sensitive_mapping_values,\n"
        "    register_runtime_sensitive_values,\n"
        ")\n"
        f"TOKEN = {sentinel_token!r}\n"
        f"REFRESH = {sentinel_refresh!r}\n"
        f"COOKIE = {sentinel_cookie!r}\n"
        "def test_failure():\n"
        "    payload = {'data': {'access_token': TOKEN, 'refresh_token': REFRESH}}\n"
        "    cookies = {'session': COOKIE}\n"
        "    register_runtime_sensitive_mapping_values(payload)\n"
        "    register_runtime_sensitive_values(*cookies.values())\n"
        "    raise RuntimeError(f'payload={payload!r}; cookies={cookies!r}')\n"
    )

    result = pytester.runpytest(
        "-vv", "--tb=long", "--showlocals", "-p", "no:utils.pytest_test_layers"
    )
    rendered = result.stdout.str() + result.stderr.str()

    assert result.ret != 0
    assert sentinel_token not in rendered
    assert sentinel_refresh not in rendered
    assert sentinel_cookie not in rendered
    assert "<redacted>" in rendered


@pytest.mark.parametrize(
    "header_name",
    [
        "Authorization",
        "Proxy-Authorization",
        "Cookie",
        "Set-Cookie",
        "Private-Token",
        "X-API-Key",
        "X-Auth-Token",
        "X-Access-Token",
        "X-CSRF-Token",
        "X-XSRF-Token",
        "X-Service-Credential",
        "X-Service-Secret",
    ],
)
@pytest.mark.parametrize(
    "line_ending",
    [pytest.param("\n", id="lf"), pytest.param("\r\n", id="crlf")],
)
def test_playwright_call_log_redacts_full_sensitive_header_line(
    header_name: str,
    line_ending: str,
) -> None:
    sentinel = "HEADER_SENTINEL_7E91C4"
    rendered = redact_runtime_output(
        line_ending.join(
            [
                "ordinary request diagnostic",
                f"  {header_name}: Scheme {sentinel}; secondary={sentinel}-tail",
                "  X-Request-ID: trace-safe-001",
                "  Content-Type: application/json",
            ]
        )
    )

    assert sentinel not in rendered
    assert rendered == line_ending.join(
        [
            "ordinary request diagnostic",
            f"  {header_name}: {REDACTED}",
            "  X-Request-ID: trace-safe-001",
            "  Content-Type: application/json",
        ]
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            "Authorization: Scheme FOLDED_SENTINEL_A\n continuation FOLDED_SENTINEL_B\nbody",
            f"Authorization: {REDACTED}\n {REDACTED}\nbody",
            id="single-fold-lf",
        ),
        pytest.param(
            "Cookie: FOLDED_SENTINEL_A\r\n\tfirst FOLDED_SENTINEL_B\r\n  second FOLDED_SENTINEL_C\r\nbody",
            f"Cookie: {REDACTED}\r\n\t{REDACTED}\r\n  {REDACTED}\r\nbody",
            id="multiple-fold-crlf",
        ),
        pytest.param(
            "X-API-Key: FOLDED_SENTINEL_A\r\n folded FOLDED_SENTINEL_B\n\tmore FOLDED_SENTINEL_C\r\nbody",
            f"X-API-Key: {REDACTED}\r\n {REDACTED}\n\t{REDACTED}\r\nbody",
            id="mixed-line-endings",
        ),
        pytest.param(
            "  Authorization: FOLDED_SENTINEL_A\n   folded FOLDED_SENTINEL_B\n  X-Request-ID: trace-safe-002\nbenign body",
            f"  Authorization: {REDACTED}\n   {REDACTED}\n  X-Request-ID: trace-safe-002\nbenign body",
            id="adjacent-sensitive-and-benign",
        ),
        pytest.param(
            "  orphan indented diagnostic\nContent-Type: application/json\n body remains ordinary",
            "  orphan indented diagnostic\nContent-Type: application/json\n body remains ordinary",
            id="orphan-indented-benign",
        ),
        pytest.param(
            "X-Auth-Token: FOLDED_SENTINEL_A\r\n\tcontinuation FOLDED_SENTINEL_B",
            f"X-Auth-Token: {REDACTED}\r\n\t{REDACTED}",
            id="no-final-newline",
        ),
    ],
)
def test_sensitive_folded_header_redacts_only_its_continuations(
    source: str,
    expected: str,
) -> None:
    rendered = redact_runtime_output(source)

    assert "FOLDED_SENTINEL" not in rendered
    assert rendered == expected


@pytest.mark.parametrize(
    ("log_prefix", "continuation_prefix"),
    [
        pytest.param("E   ", "    ", id="pytest-to-spaces"),
        pytest.param("> \t", "\t", id="arrow-to-tab"),
        pytest.param("|      ", "+  ", id="pipe-to-plus"),
    ],
)
@pytest.mark.parametrize(
    "line_ending",
    [pytest.param("\n", id="lf"), pytest.param("\r\n", id="crlf")],
)
def test_log_prefixed_sensitive_header_redacts_independent_continuation_indent(
    log_prefix: str,
    continuation_prefix: str,
    line_ending: str,
) -> None:
    source = line_ending.join(
        [
            f"{log_prefix}Authorization: Scheme FOLDED_SENTINEL_LOG",
            f"{continuation_prefix}continuation FOLDED_SENTINEL_VALUE",
            "ordinary diagnostic",
        ]
    )

    assert redact_runtime_output(source) == line_ending.join(
        [
            f"{log_prefix}Authorization: {REDACTED}",
            f"{continuation_prefix}{REDACTED}",
            "ordinary diagnostic",
        ]
    )


@pytest.mark.parametrize(
    ("sensitive_ending", "benign_ending"),
    [
        pytest.param("\n", "\n", id="lf"),
        pytest.param("\r\n", "\r\n", id="crlf"),
        pytest.param("\r\n", "\n", id="mixed"),
    ],
)
def test_deeply_indented_benign_header_terminates_sensitive_fold_state(
    sensitive_ending: str,
    benign_ending: str,
) -> None:
    source = (
        "E   Authorization: Scheme FOLDED_SENTINEL_HEADER"
        f"{sensitive_ending}        X-Request-ID: trace-safe-deep"
        f"{benign_ending}            benign folded diagnostic"
    )

    assert redact_runtime_output(source) == (
        f"E   Authorization: {REDACTED}"
        f"{sensitive_ending}        X-Request-ID: trace-safe-deep"
        f"{benign_ending}            benign folded diagnostic"
    )


def test_playwright_timeout_redacts_args_message_and_stack() -> None:
    sentinel = "HEADER_SENTINEL_64B8A2"
    exception = PlaywrightTimeoutError(
        "ordinary timeout diagnostic\n"
        f"Authorization: Basic {sentinel}\n"
        f"Cookie: session={sentinel}; Path=/"
    )
    exception._stack = (
        "ordinary stack diagnostic\n"
        f"X-API-Key: {sentinel}\n"
        f"X-Custom-Token: {sentinel}"
    )
    call = SimpleNamespace(excinfo=SimpleNamespace(value=exception))

    _redact_exception(call, set())

    rendered = "\n".join(
        [
            *map(str, exception.args),
            exception.message,
            exception._message,
            exception.stack or "",
            exception._stack or "",
        ]
    )
    assert sentinel not in rendered
    assert "Authorization: <redacted>" in rendered
    assert "Cookie: <redacted>" in rendered
    assert "X-API-Key: <redacted>" in rendered
    assert "X-Custom-Token: <redacted>" in rendered
    assert "ordinary timeout diagnostic" in rendered
    assert "ordinary stack diagnostic" in rendered


def test_playwright_transport_timeout_headers_are_redacted_in_terminal_and_allure(
    pytester,
) -> None:
    sentinel = "HEADER_SENTINEL_A18F52"
    binary = bytes([0, 255, 17, 238, 31, 224])
    pytester.syspathinsert()
    allure_dir = pytester.path / "allure-results"
    pytester.makeconftest(
        'pytest_plugins = ["utils.runtime_output_redaction"]\n'
    )
    pytester.makepyfile(
        "import json\n"
        "import logging\n"
        "import sys\n"
        "import allure\n"
        "from playwright.sync_api import TimeoutError as PlaywrightTimeoutError\n"
        f"SENTINEL = {sentinel!r}\n"
        f"BINARY = {binary!r}\n"
        "def test_transport_timeout_failure():\n"
        "    diagnostic = (\n"
        "        'ordinary transport diagnostic\\n'\n"
        "        f'Authorization: Basic {SENTINEL}\\n'\n"
        "        f'Cookie: session={SENTINEL}; Path=/\\n'\n"
        "        f'X-API-Key: {SENTINEL}'\n"
        "    )\n"
        "    error = PlaywrightTimeoutError(diagnostic)\n"
        "    error._stack = (\n"
        "        'ordinary transport stack\\n'\n"
        "        f'Proxy-Authorization: Basic {SENTINEL}\\n'\n"
        "        f'X-Custom-Token: {SENTINEL}'\n"
        "    )\n"
        "    print(diagnostic)\n"
        "    sys.stderr.write(diagnostic + '\\n')\n"
        "    logging.warning(diagnostic)\n"
        "    allure.attach(diagnostic, name='text-proof', "
        "attachment_type=allure.attachment_type.TEXT)\n"
        "    allure.attach(json.dumps({'diagnostic': diagnostic, "
        "'ordinary': 'json transport context'}), name='json-proof', "
        "attachment_type=allure.attachment_type.JSON)\n"
        "    allure.attach(BINARY, name='binary-proof', "
        "attachment_type=allure.attachment_type.PNG)\n"
        "    raise error\n"
    )

    result = pytester.runpytest(
        "-vv",
        "--tb=long",
        "-p",
        "no:utils.pytest_test_layers",
        f"--alluredir={allure_dir}",
    )

    assert result.ret != 0
    rendered = result.stdout.str() + result.stderr.str()
    assert sentinel not in rendered
    assert "ordinary transport diagnostic" in rendered
    result_files = list(allure_dir.glob("*-result.json"))
    assert len(result_files) == 1
    result_payload = json.loads(result_files[0].read_text(encoding="utf-8"))
    attachments = {
        attachment["name"]: allure_dir / attachment["source"]
        for attachment in result_payload.get("attachments", [])
    }
    textual_names = {"stdout", "stderr", "log", "text-proof", "json-proof"}
    textual_evidence = "\n".join(
        attachments[name].read_text(encoding="utf-8", errors="replace")
        for name in textual_names
    )
    status_details = json.dumps(
        result_payload.get("statusDetails", {}), ensure_ascii=False
    )
    container_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in allure_dir.glob("*-container.json")
    )
    assert sentinel not in textual_evidence
    assert sentinel not in status_details
    assert sentinel not in container_text
    assert "ordinary transport diagnostic" in textual_evidence
    assert "ordinary transport diagnostic" in status_details
    assert "json transport context" in textual_evidence
    assert attachments["binary-proof"].read_bytes() == binary
    assert all(
        sentinel.encode() not in path.read_bytes()
        for path in allure_dir.iterdir()
    )

    shutil.rmtree(pytester.path)


def test_generated_allure_result_redacts_every_failure_channel(pytester) -> None:
    pytester.syspathinsert()
    allure_dir = pytester.path / "allure-results"
    pytester.makeconftest(
        'pytest_plugins = ["utils.runtime_output_redaction"]\n'
        "import pytest\n"
        "@pytest.fixture\n"
        "def sensitive_token():\n"
        '    return "SYNTHETIC_FIXTURE_VALUE_ALLURE_001"\n'
    )
    pytester.makepyfile(
        "import json\n"
        "import logging\n"
        "import sys\n"
        "import allure\n"
        "BINARY = bytes([0, 255, 1, 254, 2, 253])\n"
        "def test_failure(sensitive_token):\n"
        "    print(f'ordinary stdout context {sensitive_token}')\n"
        "    sys.stderr.write(f'ordinary stderr context {sensitive_token}\\n')\n"
        "    logging.warning('ordinary log context %s', sensitive_token)\n"
        "    allure.attach(f'ordinary text context {sensitive_token}', "
        "name='text-proof', attachment_type=allure.attachment_type.TEXT)\n"
        "    allure.attach(json.dumps({'arbitrary': sensitive_token, "
        "'ordinary': 'json context'}), name='json-proof', "
        "attachment_type=allure.attachment_type.JSON)\n"
        "    allure.attach(BINARY, name='binary-proof', "
        "attachment_type=allure.attachment_type.PNG)\n"
        "    assert sensitive_token == 'expected', "
        "f'ordinary assertion context {sensitive_token}'\n"
    )

    result = pytester.runpytest(
        "-q",
        "-p",
        "no:utils.pytest_test_layers",
        f"--alluredir={allure_dir}",
    )

    assert result.ret != 0
    result_files = list(allure_dir.glob("*-result.json"))
    assert len(result_files) == 1
    result_payload = json.loads(result_files[0].read_text(encoding="utf-8"))
    attachments = {
        attachment["name"]: allure_dir / attachment["source"]
        for attachment in result_payload["attachments"]
    }
    all_artifacts = list(allure_dir.iterdir())
    marker = b"SYNTHETIC_FIXTURE_VALUE_ALLURE_001"
    assert all(marker not in path.read_bytes() for path in all_artifacts)

    status_details = json.dumps(result_payload["statusDetails"], ensure_ascii=False)
    text_evidence = "\n".join(
        attachments[name].read_text(encoding="utf-8")
        for name in ("stdout", "stderr", "log", "text-proof", "json-proof")
    )
    assert "<redacted>" in status_details
    assert "ordinary assertion context" in status_details
    for ordinary_context in (
        "ordinary stdout context",
        "ordinary stderr context",
        "ordinary log context",
        "ordinary text context",
        "json context",
    ):
        assert ordinary_context in text_evidence
    assert text_evidence.count("<redacted>") >= 5
    assert attachments["binary-proof"].read_bytes() == bytes([0, 255, 1, 254, 2, 253])


def test_redaction_preserves_benign_text_and_sanitizes_allure_attachment(monkeypatch) -> None:
    captured: list[str] = []

    def capture(body, *args, **kwargs):
        captured.append(body)

    class FakeAllurePluginManager:
        def __init__(self):
            self.registered = False
            self.register_count = 0
            self.unregister_count = 0

        def is_registered(self, plugin):
            return self.registered

        def register(self, plugin, name):
            self.registered = True
            self.register_count += 1

        def unregister(self, plugin):
            self.registered = False
            self.unregister_count += 1

    monkeypatch.setattr(allure, "attach", capture)
    from utils import runtime_output_redaction
    from utils.runtime_output_redaction import pytest_configure, pytest_unconfigure

    capture.file = lambda *args, **kwargs: None
    manager = FakeAllurePluginManager()
    monkeypatch.setattr(runtime_output_redaction, "allure_plugin_manager", manager)
    parent_config = SimpleNamespace(stash={})
    nested_config = SimpleNamespace(stash={})

    pytest_configure(parent_config)
    parent_wrapper = allure.attach
    pytest_configure(nested_config)
    assert allure.attach is parent_wrapper
    pytest_unconfigure(nested_config)
    assert allure.attach is parent_wrapper
    assert manager.registered is True
    allure.attach("operation=save token=BR_SECRET_MARKER_ATTACHMENT_001 status=ok")
    pytest_unconfigure(parent_config)
    pytest_unconfigure(parent_config)

    assert redact_runtime_output("ordinary diagnostic") == "ordinary diagnostic"
    assert captured == [f"operation=save token={REDACTED} status=ok"]
    assert allure.attach is capture
    assert manager.register_count == 1
    assert manager.unregister_count == 1


class _SyntheticAuthResponse:
    def __init__(self, *, status_code: int, token: str, body_marker: str):
        self.status_code = status_code
        self.text = body_marker
        self._token = token

    def json(self) -> dict:
        return {
            "success": True,
            "error": None,
            "meta": {},
            "data": {
                "access_token": self._token,
                "refresh_token": None,
                "token_type": "bearer",
                "expires_in": 3600,
            },
        }


class _SyntheticAuthClient:
    def __init__(self, response: _SyntheticAuthResponse):
        self.response = response

    def post(self, path: str, *, json: dict):
        assert path.strip("/").split("/") == ["api", "v1", "auth", "login"]
        assert set(json) == {"email", "password"}
        return self.response


@pytest.mark.parametrize(
    ("fixture_name", "failure_role"),
    [
        ("auth_token", "Primary account"),
        ("second_auth_token", "Second account"),
        ("admin_auth_token", "Admin account"),
    ],
)
def test_root_auth_fixture_returns_redacted_string_and_hides_login_body(
    fixture_name: str,
    failure_role: str,
    monkeypatch,
) -> None:
    fixtures = _load_root_auth_fixture_functions()
    sentinel = f"SYNTHETIC_SECRET_MARKER_{fixture_name.upper()}_003"
    body_marker = f"SYNTHETIC_SECRET_MARKER_{fixture_name.upper()}_BODY_003"
    fixture_function = fixtures[fixture_name].__wrapped__
    # Единый сценарий авторизации читает окружение: изолируем прогон от машины.
    email_variable = {
        "auth_token": "VALID_EMAIL",
        "second_auth_token": "SECOND_EMAIL",
        "admin_auth_token": "ADMIN_EMAIL",
    }[fixture_name]
    password_variable = {
        "auth_token": "VALID_PASSWORD",
        "second_auth_token": "SECOND_PASSWORD",
        "admin_auth_token": "ADMIN_PASSWORD",
    }[fixture_name]
    monkeypatch.setenv(email_variable, f"{fixture_name}@example.test")
    monkeypatch.setenv(password_variable, "synthetic-password")  # nosecrets: синтетические данные маскирования

    value = fixture_function(
        _SyntheticAuthClient(
            _SyntheticAuthResponse(
                status_code=200,
                token=sentinel,
                body_marker="ordinary successful response",
            )
        )
    )

    assert isinstance(value, str)
    assert isinstance(value, RedactedSecret)
    assert f"Bearer {value}" == f"Bearer {sentinel}"
    assert repr(value) == "<redacted>"
    assert saferepr(value) == "<redacted>"
    assert sentinel not in repr(value)
    assert sentinel not in saferepr(value)

    with pytest.raises(pytest.fail.Exception) as exc_info:
        fixture_function(
            _SyntheticAuthClient(
                _SyntheticAuthResponse(
                    status_code=401,
                    token=sentinel,
                    body_marker=body_marker,
                )
            )
        )
    rendered_exception = str(exc_info.value)
    assert rendered_exception == f"{failure_role}: API login HTTP 401"
    assert body_marker not in rendered_exception
    assert sentinel not in rendered_exception


@pytest.mark.parametrize(
    "run_args",
    [
        pytest.param([], id="default"),
        pytest.param(["-q"], id="quiet"),
        pytest.param(
            ["-vv", "--tb=long", "--showlocals"],
            id="verbose-long-showlocals",
        ),
    ],
)
def test_auth_fixture_repr_is_redacted_across_terminal_and_allure_sinks(
    pytester,
    run_args: list[str],
) -> None:
    sentinel = "SYNTHETIC_SECRET_MARKER_AUTH_FIXTURES_003"
    binary = bytes([0, 255, 3, 252, 7, 248])
    pytester.syspathinsert()
    allure_dir = pytester.path / "allure-results"
    pytester.makeconftest(
        'pytest_plugins = ["utils.runtime_output_redaction"]\n'
        "import pytest\n"
        "from utils.ui_runtime import RedactedSecret\n"
        f"SENTINEL = {sentinel!r}\n"
        "@pytest.fixture\n"
        "def auth_token():\n"
        "    return RedactedSecret(SENTINEL)\n"
        "@pytest.fixture\n"
        "def second_auth_token():\n"
        "    return RedactedSecret(SENTINEL)\n"
        "@pytest.fixture\n"
        "def admin_auth_token():\n"
        "    return RedactedSecret(SENTINEL)\n"
    )
    pytester.makepyfile(
        "import json\n"
        "import logging\n"
        "import sys\n"
        "import allure\n"
        f"BINARY = {binary!r}\n"
        "def test_controlled_failure(auth_token, second_auth_token, admin_auth_token):\n"
        "    print('ordinary stdout diagnostic', auth_token)\n"
        "    sys.stderr.write(f'ordinary stderr diagnostic {second_auth_token!r}\\n')\n"
        "    logging.warning('ordinary log diagnostic %r', admin_auth_token)\n"
        "    allure.attach(f'ordinary text diagnostic {auth_token!r}', "
        "name='text-proof', attachment_type=allure.attachment_type.TEXT)\n"
        "    allure.attach(json.dumps({'arbitrary': second_auth_token, "
        "'ordinary': 'json diagnostic'}), name='json-proof', "
        "attachment_type=allure.attachment_type.JSON)\n"
        "    allure.attach(BINARY, name='binary-proof', "
        "attachment_type=allure.attachment_type.PNG)\n"
        "    raise AssertionError('ordinary controlled failure')\n"
    )

    result = pytester.runpytest(
        *run_args,
        "-p",
        "no:utils.pytest_test_layers",
        f"--alluredir={allure_dir}",
    )

    assert result.ret != 0
    rendered = result.stdout.str() + result.stderr.str()
    assert sentinel not in rendered
    assert "<redacted>" in rendered
    assert "ordinary controlled failure" in rendered
    result_files = list(allure_dir.glob("*-result.json"))
    assert len(result_files) == 1
    result_payload = json.loads(result_files[0].read_text(encoding="utf-8"))
    attachments = {
        attachment["name"]: allure_dir / attachment["source"]
        for attachment in result_payload.get("attachments", [])
    }
    textual_names = {"stdout", "stderr", "log", "text-proof", "json-proof"}
    textual_evidence = "\n".join(
        attachments[name].read_text(encoding="utf-8", errors="replace")
        for name in textual_names
    )
    assert sentinel not in textual_evidence
    assert "<redacted>" in textual_evidence
    for ordinary in (
        "ordinary stdout diagnostic",
        "ordinary stderr diagnostic",
        "ordinary log diagnostic",
        "ordinary text diagnostic",
        "json diagnostic",
    ):
        assert ordinary in textual_evidence
    assert attachments["binary-proof"].read_bytes() == binary
    status_and_parameters = json.dumps(
        {
            "statusDetails": result_payload.get("statusDetails", {}),
            "parameters": result_payload.get("parameters", []),
        },
        ensure_ascii=False,
    )
    assert sentinel not in status_and_parameters
    assert "ordinary controlled failure" in status_and_parameters
    container_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in allure_dir.glob("*-container.json")
    )
    assert sentinel not in container_text
    assert all(
        sentinel.encode() not in path.read_bytes()
        for path in allure_dir.iterdir()
    )

    shutil.rmtree(pytester.path)
