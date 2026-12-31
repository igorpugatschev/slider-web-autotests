from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
UI_CONFTEST_PATH = REPO_ROOT / "tests" / "ui" / "conftest.py"


def _ui_runtime_module():
    return importlib.import_module("utils.ui_runtime")


def _load_ui_conftest():
    spec = importlib.util.spec_from_file_location(
        "ui_conftest_runtime_contract",
        UI_CONFTEST_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ui_base_url_uses_shared_api_target_by_default():
    ui_runtime = _ui_runtime_module()

    assert (
        ui_runtime.resolve_ui_base_url("https://dev.example.internal", None)
        == "https://dev.example.internal"
    )


def test_ui_base_url_allows_explicit_override():
    ui_runtime = _ui_runtime_module()

    assert (
        ui_runtime.resolve_ui_base_url(
            "https://dev.example.internal",
            "https://staging.example.internal",
        )
        == "https://staging.example.internal"
    )


def test_validate_ui_credentials_returns_complete_pair():
    ui_runtime = _ui_runtime_module()

    assert ui_runtime.validate_ui_credentials("qa@example.com", "test-password") == (
        "qa@example.com",
        "test-password",
    )


@pytest.mark.parametrize(
    ("email", "password"),
    ((None, "password"), ("qa@example.com", None), ("", "")),
)
def test_validate_ui_credentials_rejects_missing_values(email, password):
    ui_runtime = _ui_runtime_module()

    with pytest.raises(ui_runtime.MissingUICredentialsError):
        ui_runtime.validate_ui_credentials(email, password)


def test_safe_auth_diagnostics_redact_sensitive_values():
    ui_runtime = _ui_runtime_module()

    text = ui_runtime.redact_diagnostic_text(
        "login qa@example.com Bearer test-token password=private"
    )

    assert "qa@example.com" not in text
    assert "sensitive-value" not in text
    assert "private" not in text
    assert "<redacted>" in text
    assert (
        ui_runtime.safe_url_for_report(
            "https://staging.example.internal/auth/login?access_token=private#fragment"
        )
        == "https://staging.example.internal/auth/login"
    )


def test_runtime_secret_keeps_string_value_but_redacts_repr():
    ui_runtime = _ui_runtime_module()

    secret = ui_runtime.RedactedSecret("runtime-token")

    assert str(secret) == "runtime-token"
    assert repr(secret) == "<redacted>"
    assert "runtime-token" not in repr(secret)


class _FailingPage:
    def __init__(self):
        self.url = "https://staging.example.internal/auth/login?access_token=private"
        self.redaction_attempted = False

    def on(self, event, handler):
        if event == "console":
            message = type(
                "ConsoleMessage",
                (),
                {"type": "error", "text": "password=private"},
            )()
            handler(message)
        return None

    def goto(self, url):
        raise RuntimeError("login navigation failed")

    def evaluate(self, script):
        self.redaction_attempted = True

    def screenshot(self):
        return b"fake-png"

    def close(self):
        return None


class _FakeContext:
    def __init__(self):
        self.page = _FailingPage()
        self.closed = False

    def new_page(self):
        return self.page

    def close(self):
        self.closed = True


class _FakeBrowser:
    def __init__(self):
        self.context = _FakeContext()

    def new_context(self, **kwargs):
        return self.context


class _TmpPathFactory:
    def __init__(self, path: Path):
        self.path = path

    def mktemp(self, name: str) -> Path:
        return self.path


def test_auth_runtime_error_fails_instead_of_skipping(monkeypatch, tmp_path):
    ui_conftest = _load_ui_conftest()
    browser = _FakeBrowser()
    monkeypatch.setenv("VALID_EMAIL", "qa@example.com")
    monkeypatch.setenv("VALID_PASSWORD", "test-password")
    if hasattr(ui_conftest, "allure"):
        monkeypatch.setattr(ui_conftest.allure, "attach", lambda *args, **kwargs: None)

    try:
        ui_conftest.build_role_auth_storage_state(
            browser,
            "chromium",
            _TmpPathFactory(tmp_path),
            role_spec=ui_conftest.RoleCredentialSpec("PRIMARY_VALID_ACCOUNT", "VALID_EMAIL", "VALID_PASSWORD", 1),
            directory_name="ui_auth",
        )
    except BaseException as exc:
        assert isinstance(exc, pytest.fail.Exception), (
            f"Ошибка авторизации должна приводить к fail, получено: {type(exc).__name__}"
        )
    else:
        pytest.fail("Ошибка авторизации не завершила фикстуру с fail")

    assert browser.context.closed


def test_missing_credentials_remain_an_explicit_skip(monkeypatch, tmp_path):
    ui_conftest = _load_ui_conftest()
    monkeypatch.delenv("VALID_EMAIL", raising=False)
    monkeypatch.delenv("VALID_PASSWORD", raising=False)

    try:
        ui_conftest.build_role_auth_storage_state(
            _FakeBrowser(),
            "chromium",
            _TmpPathFactory(tmp_path),
            role_spec=ui_conftest.RoleCredentialSpec("PRIMARY_VALID_ACCOUNT", "VALID_EMAIL", "VALID_PASSWORD", 1),
            directory_name="ui_auth",
        )
    except BaseException as exc:
        assert isinstance(exc, pytest.skip.Exception), (
            f"Отсутствующие credentials должны приводить к skip, получено: "
            f"{type(exc).__name__}"
        )
    else:
        pytest.fail("Отсутствующие credentials не завершили фикстуру со skip")


def test_diagnostics_failure_does_not_mask_auth_failure(monkeypatch, tmp_path):
    ui_conftest = _load_ui_conftest()
    monkeypatch.setenv("VALID_EMAIL", "qa@example.com")
    monkeypatch.setenv("VALID_PASSWORD", "test-password")

    def fail_attachment(*args, **kwargs):
        raise RuntimeError("attachment unavailable")

    monkeypatch.setattr(ui_conftest.allure, "attach", fail_attachment)

    try:
        ui_conftest.build_role_auth_storage_state(
            _FakeBrowser(),
            "chromium",
            _TmpPathFactory(tmp_path),
            role_spec=ui_conftest.RoleCredentialSpec("PRIMARY_VALID_ACCOUNT", "VALID_EMAIL", "VALID_PASSWORD", 1),
            directory_name="ui_auth",
        )
    except BaseException as exc:
        assert isinstance(exc, pytest.fail.Exception), (
            "Ошибка Allure-диагностики не должна заменять исходный auth fail"
        )
    else:
        pytest.fail("Ошибка авторизации не завершила фикстуру с fail")


def test_ui_override_source_is_reported(monkeypatch):
    monkeypatch.setenv("UI_BASE_URL", "https://staging.example.internal")
    ui_conftest = _load_ui_conftest()

    report_header = ui_conftest.pytest_report_header(None)

    assert "https://staging.example.internal" in report_header
    assert "UI_BASE_URL" in report_header


def _projection(ui_runtime, role: str, *, items: int, total: int, has_next: bool = False, digest: str = "same"):
    return ui_runtime.SafePresentationInventoryProjection(
        role_label=role,
        http_status=200,
        success=True,
        data_kind="null" if items == 0 else "list",
        item_count=items,
        current_page=1,
        page_size=12,
        total_items=total,
        total_pages=0 if total == 0 else 1,
        has_next=has_next,
        has_previous=False,
        projection_hash=digest,
        two_reads_equal=True,
    )


def _role_specs(ui_runtime):
    return (
        ui_runtime.RoleCredentialSpec("THIRD_ACCOUNT", "THIRD_EMAIL", "THIRD_PASSWORD", 1),
        ui_runtime.RoleCredentialSpec("FALLBACK_TEST_ACCOUNT", "TEST_EMAIL", "TEST_PASSWORD", 2),
    )


def test_empty_role_selects_third_after_two_equal_empty_reads():
    ui_runtime = _ui_runtime_module()
    calls = []
    cardinality = {"login": 0, "get": 0, "fallback": 0, "browser": 0}

    def read(spec):
        calls.append(spec.role_label)
        cardinality["login"] += 1
        cardinality["get"] += 2
        cardinality["fallback"] += int(spec.role_label == "FALLBACK_TEST_ACCOUNT")
        value = _projection(ui_runtime, spec.role_label, items=0, total=0)
        return value, value

    selected = ui_runtime.select_empty_presentations_role(_role_specs(ui_runtime), read)
    assert selected.role_label == "THIRD_ACCOUNT"
    assert calls == ["THIRD_ACCOUNT"]
    assert cardinality == {"login": 1, "get": 2, "fallback": 0, "browser": 0}


def test_empty_role_uses_test_only_after_third_stable_non_empty():
    ui_runtime = _ui_runtime_module()
    calls = []
    cardinality = {"login": 0, "get": 0}

    def read(spec):
        calls.append(spec.role_label)
        cardinality["login"] += 1
        cardinality["get"] += 2
        count = 1 if spec.role_label == "THIRD_ACCOUNT" else 0
        value = _projection(ui_runtime, spec.role_label, items=count, total=count)
        return value, value

    selected = ui_runtime.select_empty_presentations_role(_role_specs(ui_runtime), read)
    assert selected.role_label == "FALLBACK_TEST_ACCOUNT"
    assert calls == ["THIRD_ACCOUNT", "FALLBACK_TEST_ACCOUNT"]
    assert cardinality == {"login": 2, "get": 4}


def test_empty_role_blocks_fallback_on_two_read_drift():
    ui_runtime = _ui_runtime_module()
    calls = []

    def read(spec):
        calls.append(spec.role_label)
        return (
            _projection(ui_runtime, spec.role_label, items=1, total=1, digest="one"),
            _projection(ui_runtime, spec.role_label, items=1, total=1, digest="two"),
        )

    with pytest.raises(ui_runtime.RoleInventoryDriftError):
        ui_runtime.select_empty_presentations_role(_role_specs(ui_runtime), read)
    assert calls == ["THIRD_ACCOUNT"]


def test_empty_role_blocks_when_both_candidates_are_non_empty():
    ui_runtime = _ui_runtime_module()
    calls = []

    def read(spec):
        calls.append(spec.role_label)
        value = _projection(ui_runtime, spec.role_label, items=1, total=1)
        return value, value

    with pytest.raises(ui_runtime.EmptyPresentationsTestDataBlocked):
        ui_runtime.select_empty_presentations_role(_role_specs(ui_runtime), read)
    assert calls == ["THIRD_ACCOUNT", "FALLBACK_TEST_ACCOUNT"]


def test_empty_role_missing_optional_fields_fails_closed_without_type_error():
    ui_runtime = _ui_runtime_module()
    parsed = type("Parsed", (), {"data": None, "success": True})()
    with pytest.raises(ui_runtime.RoleInventorySchemaError):
        ui_runtime.SafePresentationInventoryProjection.from_parsed_response("THIRD_ACCOUNT", 200, parsed)


def test_role_fixture_passes_variable_names_without_exposing_values():
    ui_runtime = _ui_runtime_module()
    email = "test-only" + "@" + "example.test"
    password = "TEST_ONLY_PASSWORD_VALUE_7E91"
    token = ui_runtime.RedactedSecret("TEST_ONLY_TOKEN_VALUE_7E91")
    spec = ui_runtime.RoleCredentialSpec("THIRD_ACCOUNT", "THIRD_EMAIL", "THIRD_PASSWORD", 1)
    report = repr(spec) + repr(token) + str(ui_runtime.RoleCredentialsUnavailableError(f"{spec.role_label}: {spec.email_variable}/{spec.password_variable}"))
    assert "THIRD_EMAIL" in report and "THIRD_PASSWORD" in report
    assert email not in report and password not in report and str(token) not in report


def test_role_auth_builder_uses_no_storage_value_inspection():
    ui_conftest = _load_ui_conftest()
    source = Path(ui_conftest.__file__).read_text(encoding="utf-8")
    builder = source[source.index("def build_role_auth_storage_state"):source.index("@pytest.fixture(scope=\"session\")\ndef auth_storage_state")]
    assert "localStorage.getItem" not in builder
    assert "wait_for_function" not in builder
    assert "page.evaluate" not in builder
    assert ".locator(" not in builder


def test_role_auth_builder_uses_exact_public_login_controls():
    ui_conftest = _load_ui_conftest()
    source = Path(ui_conftest.__file__).read_text(encoding="utf-8")
    builder = source[
        source.index("def build_role_auth_storage_state"):
        source.index('@pytest.fixture(scope="session")\ndef auth_storage_state')
    ]

    assert 'name="Электронная почта"' in builder
    assert 'page.get_by_label("Пароль", exact=True)' in builder
    assert 'name="Попробовать"' in builder
    assert 'page.get_by_role("textbox").all()' not in builder
    assert "email_input.click(trial=True)" in builder


class _SuccessfulControl:
    def count(self): return 1
    def is_visible(self): return True
    def is_enabled(self): return True
    def click(self, **kwargs): return None
    def fill(self, value): return None


class _SuccessfulPage:
    def __init__(self):
        self.url = "https://staging.example.internal/auth/login"
        self.closed = False
        self.loaded = False
    def on(self, event, handler): return None
    def goto(self, url, *, wait_until, timeout):
        assert wait_until == "domcontentloaded" and timeout == 60_000
        self.url = url
    def get_by_role(self, role, name=None, exact=True):
        if role == "textbox":
            assert name == "Электронная почта" and exact is True
        elif role == "button":
            assert name == "Попробовать" and exact is True
        else:
            raise AssertionError(f"Неожиданная публичная роль auth-control: {role}")
        control = _SuccessfulControl()
        control.all = lambda: [control]
        return control
    def get_by_label(self, name, exact=True):
        assert name == "Пароль" and exact is True
        return _SuccessfulControl()
    def wait_for_url(self, predicate, timeout, *, wait_until):
        assert wait_until == "commit" and timeout == 15_000
        self.url = "https://staging.example.internal/dashboard/presentations"
        assert predicate(self.url)
    def wait_for_load_state(self, state, *, timeout):
        assert "/auth/login" not in self.url
        assert state == "domcontentloaded" and timeout == 90_000
        self.loaded = True
    def reload(self, wait_until): return None
    def close(self): self.closed = True


class _SuccessfulContext:
    def __init__(self): self.page = _SuccessfulPage(); self.closed = False
    def new_page(self): return self.page
    def storage_state(self, path):
        assert self.page.loaded, "Авторизация не экспортируется до готовности публичной страницы"
        Path(path).write_text("{}", encoding="utf-8")
    def close(self): self.closed = True


class _SuccessfulBrowser:
    def __init__(self): self.context = _SuccessfulContext()
    def new_context(self, **kwargs): return self.context


def test_role_auth_state_file_is_private_and_removed(monkeypatch, tmp_path):
    ui_conftest = _load_ui_conftest()
    email = "third" + "@" + "example.test"
    monkeypatch.setenv("THIRD_EMAIL", email)
    monkeypatch.setenv("THIRD_PASSWORD", "TEST_ONLY_PASSWORD_VALUE_7E91")
    browser = _SuccessfulBrowser()
    path = Path(ui_conftest.build_role_auth_storage_state(browser, "chromium", _TmpPathFactory(tmp_path), role_spec=ui_conftest.THIRD_ACCOUNT, directory_name="role-state"))
    assert path.stat().st_mode & 0o777 <= 0o600
    assert browser.context.page.closed and browser.context.closed
    path.unlink()
    assert not path.exists()


def test_existing_primary_and_content_auth_fixtures_use_public_builder():
    source = UI_CONFTEST_PATH.read_text(encoding="utf-8")
    assert "def _build_auth_storage_state" not in source
    assert source.count("build_role_auth_storage_state(") >= 4


@pytest.mark.parametrize(
    ("exception_factory", "expected"),
    (
        (lambda runtime: runtime.RoleCredentialsUnavailableError("sentinel hidden"), "FRAMEWORK_CONTRACT_BLOCKED: RoleCredentialsUnavailableError"),
        (lambda runtime: runtime.RoleAuthenticationError("sentinel hidden"), "AUTH_BLOCKED: RoleAuthenticationError"),
        (lambda runtime: runtime.RoleInventorySchemaError("sentinel hidden"), "ORACLE_BLOCKED: RoleInventorySchemaError"),
        (lambda runtime: runtime.RoleInventoryDriftError("sentinel hidden"), "OUTCOME_UNKNOWN: RoleInventoryDriftError"),
        (lambda runtime: ConnectionError("sentinel hidden"), "PROBE_FAILURE: ConnectionError"),
        (lambda runtime: RuntimeError("sentinel hidden"), "PROBE_FAILURE: RuntimeError"),
    ),
)
def test_empty_role_fixture_maps_non_applicability_failures_without_skip(monkeypatch, exception_factory, expected):
    ui_runtime = _ui_runtime_module()
    ui_conftest = _load_ui_conftest()
    browser_calls = {"count": 0}

    def fail_selector(*args, **kwargs):
        raise exception_factory(ui_runtime)

    def forbidden_browser_builder(*args, **kwargs):
        browser_calls["count"] += 1
        raise AssertionError("browser builder must not run")

    monkeypatch.setattr(ui_conftest, "select_empty_presentations_role", fail_selector)
    monkeypatch.setattr(ui_conftest, "build_role_auth_storage_state", forbidden_browser_builder)
    with pytest.raises(pytest.fail.Exception, match=expected) as caught:
        ui_conftest.empty_presentations_role.__wrapped__()
    report = str(caught.value)
    assert "sentinel hidden" not in report
    assert browser_calls["count"] == 0


def test_empty_role_fixture_skips_only_both_stable_non_empty(monkeypatch):
    ui_runtime = _ui_runtime_module()
    ui_conftest = _load_ui_conftest()
    browser_calls = {"count": 0}

    def blocked_selector(*args, **kwargs):
        raise ui_runtime.EmptyPresentationsTestDataBlocked("sentinel hidden")

    def forbidden_browser_builder(*args, **kwargs):
        browser_calls["count"] += 1
        raise AssertionError("browser builder must not run")

    monkeypatch.setattr(ui_conftest, "select_empty_presentations_role", blocked_selector)
    monkeypatch.setattr(ui_conftest, "build_role_auth_storage_state", forbidden_browser_builder)
    with pytest.raises(pytest.skip.Exception, match="TEST_DATA_BLOCKED: EmptyPresentationsTestDataBlocked") as caught:
        ui_conftest.empty_presentations_role.__wrapped__()
    assert "sentinel hidden" not in str(caught.value)
    assert browser_calls["count"] == 0


def test_ui_scenarios_get_fresh_api_token_after_previous_token_expires(tmp_path):
    """Два pytest-сценария не делят токен, истёкший между ними; сеть не используется."""
    import os
    import subprocess
    import sys
    import textwrap

    (tmp_path / 'pytest.ini').write_text('[pytest]\n', encoding='utf-8')
    (tmp_path / 'conftest.py').write_text(textwrap.dedent(f'''
        import importlib.util
        import pytest
        from types import SimpleNamespace
        spec = importlib.util.spec_from_file_location('ui_auth_contract', {str(UI_CONFTEST_PATH)!r})
        ui = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ui)
        clock = {{'now': 0, 'logins': 0}}
        def login(*args, **kwargs):
            clock['logins'] += 1
            return ui.RedactedSecret(str(clock['now'] + 900))
        ui.login_access_token = login
        auth_token = ui.auth_token
        @pytest.fixture(scope='session')
        def api_client(): return object()
        @pytest.fixture(scope='session')
        def primary_ui_role():
            return SimpleNamespace(email_variable='VALID_EMAIL', password_variable='VALID_PASSWORD', role_label='test')
    '''), encoding='utf-8')
    (tmp_path / 'test_tokens.py').write_text(textwrap.dedent('''
        from conftest import clock
        def test_first(auth_token):
            assert int(auth_token) > clock['now']
            clock['now'] = 901
        def test_second(auth_token):
            assert int(auth_token) > clock['now'], 'Получен просроченный токен предыдущего сценария'
            assert clock['logins'] == 2
    '''), encoding='utf-8')
    result = subprocess.run(
        [sys.executable, '-m', 'pytest', '-c', str(tmp_path / 'pytest.ini'), str(tmp_path / 'test_tokens.py'), '-q'],
        cwd=REPO_ROOT, env={**os.environ, 'PYTHONPATH': str(REPO_ROOT), 'PYTHON_DOTENV_DISABLED': '1'},
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
