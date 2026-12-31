import json
import os
import re
import time
from dataclasses import replace
from pathlib import Path

import allure
import pytest
from playwright.sync_api import Browser, BrowserContext, CDPSession, Page

from config.settings import BASE_URL
from clients.api_client import APIClient
from models.dashboard import DashboardPresentationsResponse
from utils.auth import login_access_token
from utils.browser_lifecycle import close_resource
from utils.devtools_diagnostics import DevToolsDiagnostics, safe_node_id
from utils.runtime_intelligence import ChromiumRuntimeIntelligence
from utils.ui_runtime import (
    MissingUICredentialsError,
    EmptyPresentationsTestDataBlocked,
    RedactedSecret,
    RoleAuthenticationError,
    RoleCredentialSpec,
    RoleCredentialsUnavailableError,
    RoleInventorySchemaError,
    RoleInventoryDriftError,
    SafePresentationInventoryProjection,
    redact_diagnostic_text,
    resolve_ui_base_url,
    safe_url_for_report,
    validate_ui_credentials,
    select_empty_presentations_role,
)
from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    duplicate_disposable_template,
)
from tests.ui.oracles.editor_persistence import preserve_presentation_json
from utils.api_steps import authorized_get

_EXPLICIT_UI_BASE_URL = os.getenv("UI_BASE_URL")
UI_BASE_URL = resolve_ui_base_url(BASE_URL, _EXPLICIT_UI_BASE_URL)
UI_BASE_URL_SOURCE = "UI_BASE_URL" if _EXPLICIT_UI_BASE_URL else "BASE_URL"
SCREENSHOTS_DIR = Path(__file__).parent / "screenshots"
DEVTOOLS_REPORTS_DIR = Path(os.getenv("DEVTOOLS_REPORTS_DIR", "reports/devtools"))
DEVTOOLS_PROOF_ON_PASS = os.getenv("DEVTOOLS_PROOF_ON_PASS") == "1"
DEVTOOLS_ENABLED = os.getenv("DEVTOOLS_DIAGNOSTICS", "1") != "0"

# Известная презентация на основном тестовом аккаунте.
# Переопределяется через UI_PRESENTATION_ID (если у другого аккаунта другие ID).
UI_PRESENTATION_ID = int(os.getenv("UI_PRESENTATION_ID", "3739"))


def _stagger_parallel_ui_login() -> None:
    """Не отправлять несколько cold-start login navigation в одну миллисекунду."""
    worker = os.getenv("PYTEST_XDIST_WORKER", "")
    match = re.fullmatch(r"gw(\d+)", worker)
    if match:
        time.sleep(int(match.group(1)) * 3)


class _NoOpDevToolsDiagnostics:
    """Disabled diagnostics object for non-Chromium Playwright runs."""

    def __init__(self) -> None:
        self.enabled = False
        self.console_events: list[object] = []
        self.exceptions: list[object] = []
        self.network_events: list[object] = []
        self.metrics: list[object] = []

    def start(self) -> None:
        return None

    def capture_metrics(self) -> None:
        return None

    def write_proof(self, *args, **kwargs) -> None:
        return None


def pytest_report_header(config):
    return f"UI target: {UI_BASE_URL} (source: {UI_BASE_URL_SOURCE})"


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    """Software-WebGL для headless-редактора (локальный стенд без GPU).

    Редактор рендерит слайды через WebGL; в headless на машине без GPU контекст
    теряется (`CONTEXT_LOST_WEBGL`) и сгенерированный контент не материализуется.
    Включается переменной окружения UI_SOFTWARE_GL=1, чтобы не менять поведение CI.
    """
    if os.getenv("SLIDER_MATRIX_BROWSER") == "firefox":
        return {**browser_type_launch_args, "executable_path": os.environ["SLIDER_FIREFOX_EXECUTABLE"],
                "headless": True}
    if os.getenv("SLIDER_QA_CHROMIUM_EXECUTABLE"):
        browser_type_launch_args = {**browser_type_launch_args, "executable_path": os.environ["SLIDER_QA_CHROMIUM_EXECUTABLE"]}
        if os.getenv("SLIDER_MATRIX_LEDGER"):
            browser_type_launch_args["headless"] = True
    if os.getenv("UI_SOFTWARE_GL", "0") != "1":
        return browser_type_launch_args
    args = list(browser_type_launch_args.get("args", []))
    args += [
        "--use-gl=angle",
        "--use-angle=swiftshader",
        "--enable-unsafe-swiftshader",
        "--ignore-gpu-blocklist",
    ]
    return {**browser_type_launch_args, "args": args}


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """Все тесты в tests/ui/ автоматически получают marker `ui`."""
    ui_dir = str(Path(__file__).parent)
    for item in items:
        if ui_dir in str(item.fspath):
            item.add_marker(pytest.mark.ui)
    if "SLIDER_UI_SLOTS" in os.environ and not config.option.collectonly and not os.getenv("SLIDER_MATRIX_LEDGER"):
        validate_ui_schedule([i for i in items if ui_dir in str(i.fspath)], os.environ)


def validate_ui_schedule(items, env):
    if len(items) < 2:
        return
    workers = int(env.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    if workers == 1:
        if not env.get("SLIDER_UI_SERIAL_REASON", "").strip():
            raise pytest.UsageError("UI_SERIAL_REASON_REQUIRED: нужен browser-plan, -n или accounts.serial_reason")
        return
    slots = json.loads(env["SLIDER_UI_SLOTS"])
    required = ["VALID", "SECOND", "THIRD", "TEST"][:workers]
    identities = {env.get(prefix + "_EMAIL", "").strip().casefold() for prefix in required}
    if len(identities) != workers or "" in identities or not set(required) <= set(slots):
        raise pytest.UsageError("UI_WORKER_ACCOUNT_MISMATCH")
    for item in items:
        mark = item.get_closest_marker("concurrent_safe")
        if not mark or mark.args not in [("readonly",), ("owned",)]:
            raise pytest.UsageError("UI_ISOLATION_REQUIRED: " + item.nodeid)
        if mark.args == ("owned",) and "qa_owned_resources" not in item.fixturenames:
            raise pytest.UsageError("OWNED_FIXTURE_MISSING: " + item.nodeid)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when == "call":
        setattr(item, "rep_call", report)
        page = item.funcargs.get("authed_page")
        if report.failed and page is not None and not page.is_closed():
            try:
                allure.attach(page.screenshot(), name="ui-failure", attachment_type=allure.attachment_type.PNG)
                geometry = page.locator('#editorLayer #item_parent').evaluate_all("""nodes => nodes.map(node => {
                    const box = node.getBoundingClientRect(); const style = getComputedStyle(node);
                    return {id: node.dataset.id, width: box.width, height: box.height,
                        x: box.x, y: box.y, display: style.display, visibility: style.visibility,
                        transform: style.transform, svg: [...node.querySelectorAll('svg')].map(svg => {
                            const b = svg.getBoundingClientRect(); return {width:b.width,height:b.height,
                                x:b.x,y:b.y,paths:[...svg.querySelectorAll(':scope > g > path')].map(path => ({
                                    d:path.getAttribute('d'),fill:path.getAttribute('fill'),stroke:path.getAttribute('stroke')
                                }))};
                        })};
                })""")
                import json
                allure.attach(json.dumps(geometry, ensure_ascii=False), name="ui-failure-geometry",
                              attachment_type=allure.attachment_type.JSON)
            except Exception:
                # Ошибка диагностики не подменяет первоначальное падение теста.
                pass


def _should_write_devtools_proof(request) -> bool:
    report = getattr(request.node, "rep_call", None)
    if report is None:
        return False
    return DEVTOOLS_PROOF_ON_PASS or report.failed


@pytest.fixture(scope="session")
def ui_base_url() -> str:
    return UI_BASE_URL


@pytest.fixture(scope="session")
def ui_presentation_id() -> int:
    return UI_PRESENTATION_ID


@pytest.fixture
def cdp_session(page: Page, browser_name: str) -> CDPSession:
    if browser_name != "chromium":
        pytest.skip("DevTools diagnostics доступны только в chromium")
    return page.context.new_cdp_session(page)


def _runtime_json_paths() -> tuple[str, ...]:
    return tuple(
        path.strip()
        for path in os.getenv("CDP_RUNTIME_JSON_PATHS", "").split(",")
        if path.strip()
    )


def _runtime_intelligence(
    page: Page,
    browser_name: str,
    *,
    allowed_json_paths: tuple[str, ...] = (),
):
    if browser_name != "chromium":
        pytest.skip(
            "CDP runtime intelligence доступен только в Chromium; "
            f"получен browser_name={browser_name}"
        )
    session = page.context.new_cdp_session(page)
    runtime = None
    try:
        runtime = ChromiumRuntimeIntelligence(
            page=page,
            session=session,
            allowed_json_paths=tuple(
                dict.fromkeys((*_runtime_json_paths(), *allowed_json_paths))
            ),
        )
        runtime.start()
        yield runtime
    finally:
        if runtime is None:
            session.detach()
        else:
            runtime.close()


@pytest.fixture
def runtime_intelligence(page: Page, browser_name: str):
    yield from _runtime_intelligence(page, browser_name)


@pytest.fixture
def fresh_authenticated_page(browser: Browser, browser_name: str, ui_base_url: str):
    """Свежая VALID-сессия через актуальный публичный login-контракт.

    Логин один для всех UI-суит: отдельные копии фикстуры расходились при
    изменении формы входа, а проверка полей дублировала друг друга.
    """
    email, password = validate_ui_credentials(
        os.getenv("VALID_EMAIL"), os.getenv("VALID_PASSWORD")
    )
    context_options: dict[str, object] = {
        "viewport": {"width": 1440, "height": 900},
        "locale": "ru-RU",
    }
    if browser_name == "chromium":
        context_options["permissions"] = ["clipboard-read", "clipboard-write"]
    context = browser.new_context(**context_options)
    page = context.new_page()
    try:
        page.goto(f"{ui_base_url}/auth/login", wait_until="domcontentloaded")
        email_input = page.get_by_role(
            "textbox", name="Электронная почта", exact=True
        )
        password_input = page.get_by_role("textbox", name="Пароль", exact=True)
        submit = page.get_by_role("button", name="Попробовать", exact=True)
        for control in (email_input, password_input, submit):
            expect(control).to_have_count(1)
            expect(control).to_be_visible()
            expect(control).to_be_enabled()
        submit.click(trial=True)
        email_input.fill(email)
        password_input.fill(password)
        submit.click()
        page.wait_for_load_state("domcontentloaded")
        expect(page).not_to_have_url(re.compile(r".*/auth/login(?:\?.*)?$"))
        yield page
    finally:
        page.close()
        context.close()


def _diagnostics_for(page: Page, browser_name: str, request):
    """Общий старт/остановка DevTools-диагностики для одного сценария."""
    if browser_name != "chromium":
        yield _NoOpDevToolsDiagnostics()
        return

    session = page.context.new_cdp_session(page)
    output_dir = DEVTOOLS_REPORTS_DIR / safe_node_id(request.node.nodeid)
    diagnostics = DevToolsDiagnostics(
        page=page,
        session=session,
        output_dir=output_dir,
        enabled=DEVTOOLS_ENABLED,
    )
    diagnostics.start()
    yield diagnostics
    if _should_write_devtools_proof(request):
        diagnostics.write_proof()


@pytest.fixture
def devtools_diagnostics(page: Page, browser_name: str, request):
    yield from _diagnostics_for(page, browser_name, request)


@pytest.fixture
def browser_context_args(browser_context_args, browser_name: str):
    """Дефолты для всех UI-тестов: desktop viewport, base_url, locale, clipboard-разрешения.

    ВАЖНО: viewport 1440×900 — desktop. Дашборд и редактор Slider AI поддерживают
    ТОЛЬКО ПК; мобильные/планшетные viewport применяются исключительно к публичной
    части (см. tests/ui/test_responsive_public.py, который сам выставляет viewport
    через context.set_viewport_size, не трогая authed-фикстуры).

    `clipboard-read`/`clipboard-write` — chromium-specific permissions; firefox и webkit
    их не знают и падают с "Unknown permission". Поэтому отдаём только под chromium.
    UI-005 (cross-tab copy/paste) и так помечен под chromium через UI-стек.
    """
    args = {
        **browser_context_args,
        "base_url": UI_BASE_URL,
        "viewport": {"width": 1440, "height": 900},
        "locale": "ru-RU",
    }
    if browser_name == "chromium":
        args["permissions"] = ["clipboard-read", "clipboard-write"]
    video_dir = os.getenv("PLAYWRIGHT_VIDEO_DIR")
    if video_dir:
        args["record_video_dir"] = str(Path(video_dir).expanduser().resolve())
        args["record_video_size"] = {"width": 1440, "height": 900}
    return args


@pytest.fixture
def console_errors(page):
    """Собирает console-сообщения уровня error за время теста."""
    errors: list[str] = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    return errors


@pytest.fixture
def server_5xx(page):
    """Собирает HTTP-ответы со статусом 5xx за время теста."""
    failures: list[str] = []
    page.on(
        "response",
        lambda r: failures.append(f"{r.status} {r.url}") if r.status >= 500 else None,
    )
    return failures


def _attach_auth_failure_evidence(page: Page, console_errors: list[str]) -> None:
    try:
        page.evaluate(
            """() => {
                document
                    .querySelectorAll('input[name="email"], input[name="password"]')
                    .forEach((input) => {
                        input.value = '';
                        input.setAttribute('value', '');
                    });
            }"""
        )
    except Exception:
        pass

    try:
        allure.attach(
            page.screenshot(),
            name="ui-auth-failure",
            attachment_type=allure.attachment_type.PNG,
        )
    except Exception:
        pass

    try:
        allure.attach(
            safe_url_for_report(page.url),
            name="ui-auth-url",
            attachment_type=allure.attachment_type.TEXT,
        )
    except Exception:
        pass

    if console_errors:
        try:
            allure.attach(
                "\n".join(
                    redact_diagnostic_text(message) for message in console_errors[-10:]
                ),
                name="ui-auth-console-errors",
                attachment_type=allure.attachment_type.TEXT,
            )
        except Exception:
            pass


THIRD_ACCOUNT = RoleCredentialSpec("THIRD_ACCOUNT", "THIRD_EMAIL", "THIRD_PASSWORD", 1)
FALLBACK_TEST_ACCOUNT = RoleCredentialSpec("FALLBACK_TEST_ACCOUNT", "TEST_EMAIL", "TEST_PASSWORD", 2)
PRIMARY_ACCOUNT = RoleCredentialSpec(
    "PRIMARY_VALID_ACCOUNT", "VALID_EMAIL", "VALID_PASSWORD", 1
)
SECOND_ACCOUNT = RoleCredentialSpec(
    "SECOND_TEST_ACCOUNT", "SECOND_EMAIL", "SECOND_PASSWORD", 1
)
PARALLEL_UI_ACCOUNTS = (
    PRIMARY_ACCOUNT,
    SECOND_ACCOUNT,
    THIRD_ACCOUNT,
    FALLBACK_TEST_ACCOUNT,
)
EMPTY_PRESENTATION_ROLE_SPECS = (THIRD_ACCOUNT, FALLBACK_TEST_ACCOUNT)


@pytest.fixture(scope="session")
def primary_ui_role() -> RoleCredentialSpec:
    worker = os.getenv("PYTEST_XDIST_WORKER", "")
    match = re.fullmatch(r"gw(\d+)", worker)
    index = int(match.group(1)) if match else 0
    if index >= len(PARALLEL_UI_ACCOUNTS):
        pytest.fail("Недостаточно изолированных UI-аккаунтов для workers", pytrace=False)
    return PARALLEL_UI_ACCOUNTS[index]


@pytest.fixture
def auth_token(api_client, primary_ui_role: RoleCredentialSpec) -> RedactedSecret:
    """Свежий API token на сценарий: долгий worker не переиспользует истёкший JWT.

    Внутри сценария и cleanup используется один token; мутации после 401
    автоматически не повторяются. UI storage state остаётся отдельной фикстурой.
    """
    return login_access_token(
        api_client,
        email_variable=primary_ui_role.email_variable,
        password_variable=primary_ui_role.password_variable,
        role_label=primary_ui_role.role_label,
        on_missing="skip",
    )


def build_role_auth_storage_state(
    browser: Browser,
    browser_name: str,
    tmp_path_factory,
    *,
    role_spec: RoleCredentialSpec,
    directory_name: str,
) -> str:
    """Авторизовать отдельный capability-account без смешивания профилей."""
    try:
        email, password = validate_ui_credentials(
            os.getenv(role_spec.email_variable),
            os.getenv(role_spec.password_variable),
        )
    except MissingUICredentialsError as exc:
        pytest.skip(f"{role_spec.role_label}: {role_spec.email_variable}/{role_spec.password_variable}: {type(exc).__name__}")

    state_path = tmp_path_factory.mktemp(directory_name) / "storage_state.json"
    ctx_kwargs: dict = {
        "viewport": {"width": 1440, "height": 900},
        "locale": "ru-RU",
    }
    if browser_name == "chromium":
        ctx_kwargs["permissions"] = ["clipboard-read", "clipboard-write"]
    ctx = browser.new_context(**ctx_kwargs)
    page = ctx.new_page()
    console_errors: list[str] = []
    page.on(
        "console",
        lambda message: (
            console_errors.append(message.text) if message.type == "error" else None
        ),
    )
    try:
        _stagger_parallel_ui_login()
        page.goto(
            f"{UI_BASE_URL}/auth/login",
            wait_until="domcontentloaded",
            timeout=60_000,
        )
        email_input = page.get_by_role(
            "textbox",
            name="Электронная почта",
            exact=True,
        )
        password_input = page.get_by_label("Пароль", exact=True)
        submit = page.get_by_role("button", name="Попробовать", exact=True)
        for control in (email_input, password_input, submit):
            assert control.count() == 1
            assert control.is_visible()
            assert control.is_enabled()
        email_input.click(trial=True)
        submit.click(trial=True)
        email_input.fill(email)
        password_input.fill(password)
        submit.click()
        page.wait_for_url(
            lambda u: "/auth/login" not in u,
            wait_until="commit",
            timeout=15_000,
        )
        # Redirect и загрузка публичной страницы — отдельные этапы; секреты не читаем.
        page.wait_for_load_state("domcontentloaded", timeout=90_000)
        assert "/auth/login" not in page.url
        ctx.storage_state(path=str(state_path))
        state_path.chmod(0o600)
    except Exception as exc:
        pytest.fail(
            f"{role_spec.role_label}: public UI authentication failed: {type(exc).__name__}",
            pytrace=True,
        )
    finally:
        page.close()
        ctx.close()
    return str(state_path)


@pytest.fixture(scope="session")
def auth_storage_state(
    browser: Browser,
    browser_name: str,
    tmp_path_factory,
    primary_ui_role: RoleCredentialSpec,
) -> str:
    """Storage state основного QA-аккаунта."""
    path = build_role_auth_storage_state(
        browser,
        browser_name,
        tmp_path_factory,
        role_spec=primary_ui_role,
        directory_name="ui_auth",
    )
    try:
        yield path
    finally:
        Path(path).unlink(missing_ok=True)


@pytest.fixture(scope="session")
def content_auth_storage_state(
    browser: Browser,
    browser_name: str,
    tmp_path_factory,
) -> str:
    """Storage state аккаунта с презентациями и шаблонами."""
    spec = RoleCredentialSpec("CONTENT_ACCOUNT", "QA_CONTENT_EMAIL", "QA_CONTENT_PASSWORD", 1)
    path = build_role_auth_storage_state(
        browser,
        browser_name,
        tmp_path_factory,
        role_spec=spec,
        directory_name="ui_content_auth",
    )
    try:
        yield path
    finally:
        Path(path).unlink(missing_ok=True)


def _read_empty_presentation_projection(spec: RoleCredentialSpec):
    email = os.getenv(spec.email_variable)
    password = os.getenv(spec.password_variable)
    if not email or not password:
        raise RoleCredentialsUnavailableError(f"{spec.role_label}: missing {spec.email_variable}/{spec.password_variable}")
    with APIClient() as client:
        login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        if login.status_code != 200:
            raise RoleAuthenticationError(f"{spec.role_label}: login HTTP {login.status_code}")
        token = RedactedSecret(login.json().get("data", {}).get("access_token") or "")
        if not token:
            raise RoleAuthenticationError(f"{spec.role_label}: login token absent")
        reads = []
        for _ in range(2):
            response = authorized_get(client, "/api/v1/dashboard/presentation", token, params={"page": 1, "limit": 12, "title": "my"})
            try:
                parsed = DashboardPresentationsResponse.model_validate(response.json())
                reads.append(SafePresentationInventoryProjection.from_parsed_response(spec.role_label, response.status_code, parsed))
            except Exception as exc:
                raise RoleInventorySchemaError(f"{spec.role_label}: inventory schema {type(exc).__name__}") from None
        equal = reads[0].projection_hash == reads[1].projection_hash
        return replace(reads[0], two_reads_equal=equal), replace(reads[1], two_reads_equal=equal)


@pytest.fixture(scope="session")
def empty_presentations_role() -> RoleCredentialSpec:
    try:
        return select_empty_presentations_role(EMPTY_PRESENTATION_ROLE_SPECS, _read_empty_presentation_projection)
    except EmptyPresentationsTestDataBlocked as exc:
        pytest.skip(f"TEST_DATA_BLOCKED: {type(exc).__name__}")
    except RoleCredentialsUnavailableError as exc:
        pytest.fail(f"FRAMEWORK_CONTRACT_BLOCKED: {type(exc).__name__}", pytrace=True)
    except RoleAuthenticationError as exc:
        pytest.fail(f"AUTH_BLOCKED: {type(exc).__name__}", pytrace=True)
    except RoleInventorySchemaError as exc:
        pytest.fail(f"ORACLE_BLOCKED: {type(exc).__name__}", pytrace=True)
    except RoleInventoryDriftError as exc:
        pytest.fail(f"OUTCOME_UNKNOWN: {type(exc).__name__}", pytrace=True)
    except Exception as exc:
        pytest.fail(f"PROBE_FAILURE: {type(exc).__name__}", pytrace=True)


@pytest.fixture(scope="session")
def empty_presentations_auth_storage_state(browser: Browser, browser_name: str, tmp_path_factory, empty_presentations_role):
    path = build_role_auth_storage_state(browser, browser_name, tmp_path_factory, role_spec=empty_presentations_role, directory_name="ui_empty_presentations_auth")
    try:
        yield path
    finally:
        Path(path).unlink(missing_ok=True)


@pytest.fixture
def empty_presentations_authed_context(browser: Browser, browser_context_args, empty_presentations_auth_storage_state):
    ctx = browser.new_context(**browser_context_args, storage_state=empty_presentations_auth_storage_state)
    yield ctx
    ctx.close()


@pytest.fixture
def empty_presentations_authed_page(empty_presentations_authed_context):
    page = empty_presentations_authed_context.new_page()
    yield page
    page.close()


@pytest.fixture(scope="session")
def content_auth_token(api_client) -> RedactedSecret:
    """API token того же Editor content-account, без изменения role model."""
    return login_access_token(
        api_client,
        email_variable="QA_CONTENT_EMAIL",
        password_variable="QA_CONTENT_PASSWORD",
        role_label="Editor content-account",
        on_missing="skip",
    )


@pytest.fixture(scope="session")
def content_presentation_id() -> int:
    """Configured existing presentation of the QA_CONTENT capability account."""
    value = os.getenv("QA_CONTENT_PRESENTATION_ID", "").strip()
    assert value.isdigit(), (
        "QA_CONTENT_PRESENTATION_ID должен содержать числовой presentation ID"
    )
    return int(value)


@pytest.fixture(scope="session")
def content_template_id() -> int:
    """Configured existing template of the QA_CONTENT capability account."""
    value = os.getenv("QA_CONTENT_TEMPLATE_ID", "").strip()
    assert value.isdigit(), (
        "QA_CONTENT_TEMPLATE_ID должен содержать числовой web presentation ID"
    )
    return int(value)


@pytest.fixture
def content_presentation_snapshot(
    api_client,
    content_auth_token: RedactedSecret,
    content_presentation_id: int,
    content_authed_page: Page,
):
    """API snapshot/restore готовой QA_CONTENT presentation."""
    with preserve_presentation_json(
        api_client,
        content_auth_token,
        content_presentation_id,
    ) as snapshot:
        try:
            yield snapshot
        finally:
            if not content_authed_page.is_closed():
                content_authed_page.close()


@pytest.fixture
def content_template_snapshot(
    api_client,
    content_auth_token: RedactedSecret,
    content_template_id: int,
):
    """API snapshot/restore готового QA_CONTENT template."""
    with preserve_presentation_json(
        api_client,
        content_auth_token,
        content_template_id,
    ) as snapshot:
        yield snapshot


@pytest.fixture
def content_disposable_presentation(
    api_client,
    content_auth_token: RedactedSecret,
) -> int:
    """Временная презентация content-account с обязательным cleanup.

    Fixture запрещена по умолчанию: её включает только локальный capability-флаг.
    Ролевая модель и существующие презентации/шаблоны аккаунта не изменяются.
    """
    if os.getenv("QA_CONTENT_ALLOW_DISPOSABLE", "").lower() != "true":
        pytest.skip(
            "QA_CONTENT_ALLOW_DISPOSABLE=true не задан: "
            "создание временных данных content-account запрещено"
        )

    presentation_id = create_disposable_presentation(
        api_client,
        content_auth_token,
    )
    try:
        yield presentation_id
    finally:
        delete_presentation(
            api_client,
            content_auth_token,
            presentation_id,
            owner="qa-content-readiness",
        )


@pytest.fixture
def content_disposable_template(
    api_client,
    content_auth_token: RedactedSecret,
) -> int:
    """Дубликат configured template с обязательным cleanup."""
    if os.getenv("QA_CONTENT_ALLOW_DISPOSABLE", "").lower() != "true":
        pytest.skip(
            "QA_CONTENT_ALLOW_DISPOSABLE=true не задан: "
            "создание временных данных content-account запрещено"
        )

    source_template_id = os.getenv("QA_CONTENT_TEMPLATE_ID", "").strip()
    assert source_template_id.isdigit(), (
        "QA_CONTENT_TEMPLATE_ID должен содержать числовой web presentation ID"
    )
    template_id = duplicate_disposable_template(
        api_client,
        content_auth_token,
        int(source_template_id),
    )
    try:
        yield template_id
    finally:
        delete_presentation(
            api_client,
            content_auth_token,
            template_id,
            owner="qa-content-template-readiness",
        )


@pytest.fixture(scope="session")
def browser(launch_browser):
    instance = launch_browser()
    try:
        yield instance
    finally:
        close_resource(instance, "browser_close")


def _context_with_state(browser: Browser, browser_context_args, storage_state):
    """BrowserContext с уже подгруженной авторизацией и закрытием после сценария."""
    ctx = browser.new_context(**browser_context_args, storage_state=storage_state)
    try:
        yield ctx
    finally:
        close_resource(ctx, "context_close")


@pytest.fixture
def authed_context(browser: Browser, browser_context_args, auth_storage_state) -> BrowserContext:
    """BrowserContext с уже подгруженной авторизацией (cookies + localStorage).

    Всегда desktop 1440×900 (унаследовано из browser_context_args). Мобильную/
    планшетную версию дашборда/редактора Slider AI не поддерживает — поэтому
    в authed-тестах viewport не варьируется.
    """
    yield from _context_with_state(browser, browser_context_args, auth_storage_state)


@pytest.fixture
def content_authed_context(
    browser: Browser,
    browser_context_args,
    content_auth_storage_state,
) -> BrowserContext:
    """BrowserContext capability-account с шаблонами."""
    yield from _context_with_state(browser, browser_context_args, content_auth_storage_state)


@pytest.fixture
def authed_page(authed_context: BrowserContext):
    """Готовая страница в авторизованном контексте."""
    page = authed_context.new_page()
    yield page
    page.close()


@pytest.fixture
def content_authed_page(content_authed_context: BrowserContext):
    """Страница capability-account для template/Smart Object сценариев."""
    page = content_authed_context.new_page()
    yield page
    if not page.is_closed():
        page.close()


@pytest.fixture
def authed_runtime_intelligence(authed_page: Page, browser_name: str):
    yield from _runtime_intelligence(authed_page, browser_name)


@pytest.fixture
def content_runtime_intelligence(content_authed_page: Page, browser_name: str):
    yield from _runtime_intelligence(
        content_authed_page,
        browser_name,
        allowed_json_paths=("/api/v3/library/tree",),
    )


@pytest.fixture
def authed_devtools_diagnostics(authed_page: Page, browser_name: str, request):
    yield from _diagnostics_for(authed_page, browser_name, request)


@pytest.fixture
def qa_run_namespace(request):
    """Разные browser/run/node получают разные имена и в матрице, и serial."""
    from hashlib import sha256
    from uuid import uuid4
    prefix = os.getenv("SLIDER_MATRIX_NAMESPACE") or f"slider-local-{uuid4().hex[:12]}"
    return prefix + "-" + sha256(request.node.nodeid.encode()).hexdigest()[:12]


@pytest.fixture
def qa_owned_resources(qa_run_namespace):
    from utils.concurrent_runs import OwnedResources
    return OwnedResources(qa_run_namespace)


@pytest.fixture
def qa_artifact_dir(qa_run_namespace):
    directory = DEVTOOLS_REPORTS_DIR / "scenarios" / qa_run_namespace
    directory.mkdir(parents=True, mode=0o700)
    return directory


@pytest.fixture(autouse=True)
def isolated_scenario_artifacts(request, monkeypatch):
    """Старые тесты с env-путём также получают отдельный каталог каждого node."""
    if request.node.get_closest_marker("concurrent_safe"):
        directory = request.getfixturevalue("qa_artifact_dir")
        monkeypatch.setenv("SLIDER_QA_EVIDENCE_DIR", str(directory))
        if os.getenv("SLIDER_MATRIX_BROWSER"):
            allure.dynamic.parameter("browser_brand", os.environ["SLIDER_MATRIX_BROWSER"])


@pytest.fixture
def owned_presentation_factory(api_client, auth_token, qa_owned_resources, qa_artifact_dir):
    from tests.ui.owned_presentations import OwnedPresentationFactory
    factory = OwnedPresentationFactory(api_client, auth_token, qa_owned_resources, qa_artifact_dir / "resources.json")
    try:
        yield factory
    finally:
        factory.cleanup_remaining()
