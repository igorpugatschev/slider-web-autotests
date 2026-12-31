"""Отдельный журнал фаз pytest на каждый процесс браузера."""
import json
import os
from pathlib import Path
from contextlib import ExitStack
import pytest
from utils.concurrent_runs import ResourceLease, account_key
from utils.browser_lifecycle import close_resource
from scripts.browser_matrix_watchdog import atomic_json


def validate_browser_identity(brand: str, user_agent: str) -> None:
    if brand == "firefox":
        if "Firefox/" not in user_agent or "Chrome/" in user_agent:
            raise ValueError("Ожидался Firefox")
        return
    if "Chrome/" not in user_agent:
        raise ValueError("Браузер не относится к Chromium")
    signatures = {"yandex": "YaBrowser/", "edge": "Edg/"}
    if brand not in {"chrome", *signatures}:
        raise ValueError("Неизвестный профиль браузера")
    present = {name for name, signature in signatures.items() if signature in user_agent}
    expected = set() if brand == "chrome" else {brand}
    if present != expected:
        raise ValueError("Запущенный браузер не соответствует профилю")


def pytest_configure(config):
    global _config
    if not os.getenv("SLIDER_MATRIX_LEDGER"):
        return
    _config = config
    _reports.clear()
    config._matrix_reports = []
    config._matrix_leases = ExitStack()
    config.addinivalue_line("markers", "concurrent_safe(mode): проверена изоляция readonly/owned")


def reject(config, code, nodeid=None):
    config._matrix_issue = {"phase": "collection", "code": code, "nodeid": nodeid}
    raise pytest.UsageError(code)


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    if not hasattr(config, "_matrix_reports"):
        return
    expected = json.loads(os.environ["SLIDER_MATRIX_NODES"])
    if [i.nodeid for i in items] != expected:
        reject(config, "COLLECTION_PLAN_MISMATCH")
    forbidden = {"second_auth_token", "admin_auth_token", "db_client", "content_authed_context", "content_authed_page"}
    for item in items:
        mark = item.get_closest_marker("concurrent_safe")
        if (not mark or mark.args not in [("readonly",), ("owned",)]
                or forbidden.intersection(item.fixturenames)
                or any(item.get_closest_marker(m) for m in ("adversarial", "security", "rate_limit"))):
            reject(config, "CONCURRENCY_NOT_ALLOWED", item.nodeid)
        if mark.args == ("owned",) and "qa_owned_resources" not in item.fixturenames:
            reject(config, "OWNED_FIXTURE_MISSING", item.nodeid)
    config._matrix_collected = [i.nodeid for i in items]


@pytest.fixture(scope="session", autouse=True)
def matrix_account_lease(request):
    config = request.config
    if not hasattr(config, "_matrix_reports"):
        yield
        return
    root = Path(os.environ["SLIDER_MATRIX_LEASE_ROOT"])
    target = os.environ["BASE_URL"]
    email = os.environ["VALID_EMAIL"]
    with ResourceLease(root, account_key(target, email)):
        # Проверяем каноническую личность сервера, а не только названия переменных.
        from clients.api_client import APIClient
        from utils.auth import login_access_token
        with APIClient() as client:
            token = login_access_token(client, email_variable="VALID_EMAIL", password_variable="VALID_PASSWORD",
                                       role_label="Изолированный аккаунт", on_missing="fail")
            response = client.get("/api/v1/user", headers={"Authorization": f"Bearer {token}"})
            if response.status_code != 200:
                pytest.fail("Не удалось подтвердить личность аккаунта", pytrace=False)
            actual = response.json().get("data", {}).get("email")
            if not isinstance(actual, str) or not actual.strip():
                pytest.fail("Сервер не вернул каноническую личность", pytrace=False)
            if actual.strip().casefold() != email.strip().casefold():
                # Алиас также занимает каноническую блокировку до завершения сессии.
                config._matrix_leases.enter_context(ResourceLease(root, account_key(target, actual)))
        yield


@pytest.fixture(scope="session", autouse=True)
def matrix_browser_readiness(request, matrix_account_lease):
    if not hasattr(request.config, "_matrix_reports"):
        return
    browser = request.getfixturevalue("browser")
    context = browser.new_context()
    try:
        user_agent = context.new_page().evaluate("navigator.userAgent")
        brand = os.environ["SLIDER_MATRIX_BROWSER"]
        try:
            validate_browser_identity(brand, user_agent)
        except ValueError:
            pytest.fail("Запущенный браузер не соответствует профилю", pytrace=False)
        request.config._matrix_browser = {"brand": brand, "version": browser.version, "headless": True}
    finally:
        close_resource(context, "readiness_context_close")


def pytest_runtest_logstart(nodeid, location):
    if _config is not None:
        _config._matrix_current_nodeid = nodeid
        write_ledger(_config)


def pytest_runtest_logreport(report):
    # Хук без config получает только текущий процесс; журнал не разделяется между детьми.
    if os.getenv("SLIDER_MATRIX_LEDGER"):
        result = {"nodeid": report.nodeid, "when": report.when, "outcome": report.outcome,
                  "duration_ms": round(report.duration * 1000)}
        if report.failed:
            crash = getattr(report.longrepr, "reprcrash", None)
            reason = getattr(crash, "message", "")
            result["code"] = (
                "TEST_ASSERTION" if reason.startswith("AssertionError") else "TEST_EXCEPTION"
            ) if report.when == "call" else f"TEST_{report.when.upper()}_ERROR"
        _reports.append(result)
        if _config is not None:
            write_ledger(_config)


_reports = []
_config = None


def write_ledger(config, exitstatus=None):
    atomic_json(Path(os.environ["SLIDER_MATRIX_LEDGER"]), {
        "finished": exitstatus is not None, "exitstatus": exitstatus,
        "collected": getattr(config, "_matrix_collected", []),
        "browser": getattr(config, "_matrix_browser", {}), "reports": _reports,
        "current_nodeid": getattr(config, "_matrix_current_nodeid", None),
        "issue": getattr(config, "_matrix_issue", None),
    })


def pytest_sessionfinish(session, exitstatus):
    if not hasattr(session.config, "_matrix_reports"):
        return
    write_ledger(session.config, int(exitstatus))
    session.config._matrix_leases.close()
